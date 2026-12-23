"""
Dữ liệu cho trang THỐNG KÊ (``/stats``): đếm tín hiệu của DE từ lần nạp config mới nhất tới giờ, theo bốn bước của một phễu:

    tín hiệu thô  ->  được phát (tín hiệu cuối)  ->  tại điểm trigger có epoch  ->  OE đặt lệnh đúng lúc (sổ lệnh OE ở db3)

Mỗi bước trả lời một câu hỏi của chủ hệ:
  * THÔ: bao nhiêu nến có tín hiệu thô của chiến lược (``{strategy_signal}_*``) kể từ lần nạp config mới nhất. Số ngày đếm từ giờ nạp tới bây giờ.
  * ĐƯỢC PHÁT: bao nhiêu tín hiệu cuối DE đã ghi (``{final_signal}_*``); nối với tín hiệu thô bằng GỐC đọc từ comment của tín hiệu cuối (``chart_data.origin_from_comment``). Tín hiệu thô không được phát thì có LÝ DO:
    xét lại bằng chính ``decision_engine.evaluate`` trên nến Core và kết quả yếu tố trend đã lưu (hậu kiến, mọi nến trend đã về): bị hủy bởi tín hiệu thô ngược chiều, trend không đồng thuận trong số nến dời,
    nến trend ở điểm epoch không bao giờ về, hoặc luật nói phát mà DE không phát (nến epoch về trễ hơn cửa sổ chờ thì là THEO THIẾT KẾ; còn lại là ``unexplained``, cần xem);
  * EPOCH: với mỗi tín hiệu cuối, nến trigger đóng lúc ``Ce`` có nến trend nào của từng yếu tố đóng đúng ``Ce`` không (danh sách nến trend của Core): mọi yếu tố, một phần, không yếu tố nào;
  * OE: tín hiệu cuối nào có dòng trong sổ lệnh OE (Redis db3, ``L_OE_{TÀI KHOẢN}_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}:{mốc}``), lệnh đầu tiên tạo sau lúc DE ghi tín hiệu bao lâu và có trong hạn hiệu lực không.

Nguồn bằng chứng, tất cả là lệnh ĐỌC: nến Core (danh sách nến, ``tmu``), kết quả chiến lược và yếu tố, tín hiệu cuối, hạn lưu còn lại của từng tín hiệu cuối (suy giờ DE ghi, như trang Audit) và sổ lệnh OE.
Mốc "lần nạp config mới nhất" Redis không lưu (``L_CONFIG:{phiên bản}`` chỉ có văn bản config); nó đọc từ dòng log ``event=config_uploaded version=N new_version=True`` (chủ hệ chốt 30/11: cách A, không đổi engine).
Tín hiệu cuối chỉ lưu ``retention_seconds`` (7 ngày) nên cửa sổ đếm không bao giờ dài hơn mức đó (chủ hệ chốt: 7 ngày gần nhất là đủ); khi bị cắt, trang ghi rõ.

Sổ lệnh OE là hợp đồng của hệ thống KHÁC (OE, ngoài repo): vị trí (``OE_LEDGER_DB``, ``OE_LEDGER_PREFIX``) viết ở đây, không ở ``de_config.yaml``, vì sửa config tạo phiên bản mới và làm dịch mốc đếm.
Đồng hồ OE là máy khác nên cho phép lệch ``OE_CLOCK_SKEW_SECONDS``.

File này KHÔNG làm các việc sau: không ghi, xoá hay đặt hạn gì ở Redis; không tự quyết luật nào (chỉ GỌI ``evaluate``/``register`` và các hàm đọc của trang Audit); không có tham số vận hành nào ngoài các hằng số có chú thích ở đầu file;
không tự làm mới (trang tính khi mở và khi bấm Refresh, không có vòng hẹn giờ).
"""

from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import redis

from de.src import configuration
from de.src.chart import audit_data, chart_data
from de.src.chart import audit_rules as rules
from de.src.data_engine import STAMP_FORMAT, pair_list_key, read_candles, read_module
from de.src.decision_engine import Registration, TrendRef, evaluate, register
from de.src.trading_hour import (
    ALLOWED,
    OUTSIDE,
    UNKNOWN,
    Calendars,
    Verdict,
    closed_reason,
)
from de.src.util import module_token

OE_LEDGER_DB = 3
OE_LEDGER_PREFIX = "L_OE"
OE_LEDGER_SCHEMA = "3"
OE_ON_TIME_SECONDS = 10.0  # chủ hệ chốt 30/11: lệnh phải tạo trong vòng 10 giây sau khi DE ghi tín hiệu cuối (và trong hạn hiệu lực)
OE_CLOCK_SKEW_SECONDS = 2.0  # đồng hồ OE khác máy với Redis của DE: lệch tới mức này không bị coi là lệnh tạo TRƯỚC khi tín hiệu có
OE_WAITING_GRACE_SECONDS = 5.0  # tín hiệu vừa phát chưa quá ``OE_ON_TIME_SECONDS`` + mức này mà chưa có lệnh thì chưa tính là thiếu
ATTENTION_MAX = 80
ROWS_MAX = 3000
SLICE_LEAD_BARS = 60  # số nến trigger lấy TRƯỚC một tín hiệu thô khi xét lại nó: đủ để ATR có giá trị (``evaluate`` không phát nến chưa có ATR)
LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
LOG_FILES = ("de_run_load_config.log*", "de_run_publisher.log*")
_CONFIG_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ .*event=config_uploaded version=(\d+) new_version=True")
_LEG_CREATED = re.compile(r"^L\d+_created_at$")
_LEG_STATUS = re.compile(r"^L(\d+)_status$")

Clock = Callable[[], float]

# Số phận của một tín hiệu thô không được phát (khoá của ``reasons``).
PUBLISHED, PENDING, CANCELLED, DISAGREED, EPOCH_MISSING, LATE_EPOCH, TRADING_HOUR, UNEXPLAINED, TOO_OLD = (
    "published", "pending", "cancelled", "disagreed", "epochMissing", "lateEpoch", "tradingHour", "unexplained", "tooOld",
)  # fmt: skip
REASON_ORDER = (PUBLISHED, PENDING, DISAGREED, CANCELLED, EPOCH_MISSING, LATE_EPOCH, TRADING_HOUR, UNEXPLAINED, TOO_OLD)
# Tên và một câu giải thích của từng số phận (hiển thị trên trang: tiếng Anh đơn giản, câu ngắn).
REASON_TEXT = {
    PUBLISHED: ("Published", "DE saved a final signal for it."),
    PENDING: ("Still being decided", "It is too recent: DE may still be waiting for trend candles, or may still shift it to a later candle."),
    DISAGREED: ("Trend did not agree", "No candle in the shift range had every trend series pointing the same way. DE dropped it. This is the normal filter at work."),
    CANCELLED: ("Cancelled by an opposite signal", "A raw signal in the other direction came first, so the waiting one was cancelled."),
    EPOCH_MISSING: ("Epoch candle never came", "A trend candle that closes at the same moment as the trigger candle never reached DE, so DE dropped the signal."),
    LATE_EPOCH: ("Epoch candle came too late", "The trend candle that closes at the same moment came after the wait window. DE does not guess, so it dropped the signal. This is by design."),
    TRADING_HOUR: ("Outside the trading hours", "The trading hour rule is on and the entry time was too close to the open or the close of a broker, or inside a closed time, so DE did not publish it."),
    UNEXPLAINED: ("Needs a look", "The decision rule would publish it, but DE did not, and a late trend candle does not explain it. Look at it on the Audit page."),
    TOO_OLD: ("Too old to check", "The candle is no longer in Core's candle list, so the reason cannot be worked out. It is counted as not published."),
}
ORPHAN_TITLE = "Published, raw signal not found"  # tín hiệu cuối không nối được với tín hiệu thô nào (chỉ ở bảng chi tiết)
EPOCH_BUCKETS = ("all", "some", "none", "unknown")
EPOCH_TEXT = {
    "all": ("Every trend series", "Every trend series has a candle that closes at the same moment as the trigger candle. All of them were at an epoch point."),
    "some": ("Some trend series", "At least one trend series, but not all, has a candle that closes at the same moment as the trigger candle."),
    "none": ("No trend series", "No trend candle closes at the same moment, so DE used the latest closed candle of each series."),
    "unknown": ("Not known", "Core's candle list does not reach back far enough to tell."),
}
OE_STATES = ("onTime", "late", "expired", "early", "missing", "closed", "held", "waiting", "notFollowed")
OE_TEXT = {
    "onTime": ("On time", "Every order was created within {seconds:g} seconds of DE publishing the signal, and before it expired."),
    "late": ("Late", "An order was created, but more than {seconds:g} seconds after DE published the signal."),
    "expired": ("After expiry", "An order was created after the signal's valid-until time."),
    "early": ("Before the signal", "An order is dated before DE published the signal. The clocks of the two machines may differ."),
    "missing": ("No order", "The OE ledger has no order for this signal, although OE places orders for this strategy, and no open position explains it."),
    "closed": ("Market closed at the broker", "No order, and the calendar of every account says the market was closed at that moment, so OE skipped it. This is expected."),
    "held": ("Skipped by OE", "OE already had an open position in the same direction on this channel, so it placed no new order. This is OE's own rule."),
    "waiting": ("Too recent", "Published a moment ago. OE may still be placing the order."),
    "notFollowed": ("Not followed by OE", "OE has no order for any signal of this strategy, so it does not seem to listen to its channel. These are not counted as missed."),
}


# -- mốc nạp config và cửa sổ đếm ----------------------------------------------------------------------------------------------------------------


def config_loaded_at(version: int, log_dir: Path | None = None) -> pd.Timestamp | None:
    """Giờ (UTC, không múi giờ) phiên bản config ``version`` được nạp lần đầu, đọc từ dòng log ``event=config_uploaded version=N new_version=True`` (log ghi giờ máy: đổi sang UTC). Tìm ở log của ``--load-config``
    rồi log của publisher (kể cả các bản đã xoay vòng). Không thấy (log mất, hoặc phiên bản nạp trước khi log còn) thì None."""
    found: pd.Timestamp | None = None
    directory = LOG_DIR if log_dir is None else log_dir
    for pattern in LOG_FILES:
        for path in sorted(directory.glob(pattern)):
            try:
                with path.open(encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        if "event=config_uploaded" not in line:
                            continue
                        match = _CONFIG_LINE.match(line)
                        if match and int(match.group(2)) == version:
                            moment = pd.Timestamp(datetime.strptime(match.group(1), STAMP_FORMAT).astimezone(timezone.utc)).tz_localize(None)
                            found = moment if found is None else min(found, moment)
            except OSError:
                continue
        if found is not None:
            return found
    return None


def counting_window(now: float, loaded_at: pd.Timestamp | None, retention_seconds: float) -> dict[str, Any]:
    """Cửa sổ đếm: từ lần nạp config mới nhất (``loaded_at``) tới ``now``, nhưng không xa hơn ``retention_seconds`` (tín hiệu cuối chỉ lưu chừng đó). ``limited`` đúng khi mốc nạp không biết hoặc xa hơn mức lưu."""
    oldest = pd.Timestamp(now - retention_seconds, unit="s")
    limited = loaded_at is None or loaded_at < oldest
    start = oldest if limited else loaded_at
    return {"start": start, "limited": limited, "loadedAt": loaded_at, "days": round((now - rules.epoch_seconds(start)) / 86400, 2)}


# -- các hàm thuần: số phận tín hiệu thô, epoch, lệnh OE -----------------------------------------------------------------------------------------


def classify_unpublished(
    unpublished: Sequence[pd.Timestamp],
    raw: pd.DataFrame,
    candles: pd.DataFrame,
    trends: Mapping[str, pd.DataFrame],
    registration: Registration,
    *,
    max_shift_bars: int,
    atr_period: int,
    stop_entry: bool,
) -> dict[pd.Timestamp, tuple[str, pd.Timestamp | None]]:
    """Số phận của các tín hiệu thô (giờ mở nến) mà DE KHÔNG phát, theo luật của ``decision_engine.evaluate`` chạy trên nến Core và hướng yếu tố trend đã tính lại, khi mọi nến trend đã về (hậu kiến).
    Mỗi tín hiệu xét trên một đoạn nến ngắn quanh nó (``SLICE_LEAD_BARS`` nến trước để ATR có giá trị, và các nến dời sau nó) cùng các tín hiệu thô nằm trong đoạn đó: luật chỉ nhìn tới ``max_shift_bars`` nến sau nến tín hiệu.
    Mã: ``TOO_OLD`` (nến không còn trong bảng nến), ``UNEXPLAINED`` (luật nói PHÁT mà DE không phát: kèm nến phát; người gọi tách tiếp ca nến epoch về trễ), ``EPOCH_MISSING`` (luật bỏ vì nến epoch không có),
    ``CANCELLED`` (chạy riêng một mình thì phát, nên bị tín hiệu ngược chiều hủy) hoặc ``DISAGREED`` (chạy riêng cũng không phát: trend không đồng thuận)."""
    position = {pd.Timestamp(stamp): index for index, stamp in enumerate(candles["bartime"])}

    def origins(fires: Sequence[pd.Series]) -> dict[pd.Timestamp, pd.Timestamp]:
        found: dict[pd.Timestamp, pd.Timestamp] = {}
        for fire in fires:
            fired = pd.Timestamp(fire["bartime"])
            origin = chart_data.origin_from_comment(str(fire["signal_reason"]), fired)
            if origin is not None:
                found[origin.bar] = fired
        return found

    result: dict[pd.Timestamp, tuple[str, pd.Timestamp | None]] = {}
    for bar in unpublished:
        index = position.get(bar)
        if index is None:
            result[bar] = (TOO_OLD, None)
            continue
        window = candles.iloc[max(0, index - SLICE_LEAD_BARS) : index + max_shift_bars + 2].reset_index(drop=True)
        settled = frozenset(window["bartime"])
        near = raw.loc[(raw["bartime"] >= window["bartime"].iloc[0]) & (raw["bartime"] <= window["bartime"].iloc[-1])]

        def run(frame: pd.DataFrame, window: pd.DataFrame = window, settled: frozenset[pd.Timestamp] = settled) -> Any:
            return evaluate(
                frame, window, trends, registration, max_shift_bars=max_shift_bars, lookback_bars=len(window), atr_period=atr_period, stop_entry=stop_entry, skipped=frozenset(), settled=settled
            )

        full = run(near)
        would = origins(full.fires)
        if bar in would:
            result[bar] = (UNEXPLAINED, would[bar])
        elif any(pd.Timestamp(origin) == bar for origin, _ in full.dropped):
            result[bar] = (EPOCH_MISSING, None)
        else:
            alone = run(near.loc[near["bartime"] == bar])
            result[bar] = (CANCELLED, None) if bar in origins(alone.fires) else (EPOCH_MISSING, None) if any(pd.Timestamp(origin) == bar for origin, _ in alone.dropped) else (DISAGREED, None)
    return result


def epoch_summary(
    close: pd.Timestamp, refs: Sequence[TrendRef], stamps: Mapping[str, Mapping[pd.Timestamp, pd.Timestamp]], used: Mapping[str, tuple[str, pd.Timestamp]]
) -> dict[str, Any]:
    """Nến trigger đóng lúc ``close`` có ở điểm epoch không, theo danh sách nến trend của Core (``stamps``: khung thành {giờ MỞ: giờ ĐÓNG đúng cái DE đã dùng} của các nến, tăng dần). Mỗi yếu tố: có nến đóng đúng ``close`` thì là điểm epoch của nó
    (``audit_rules.trend_reference``); danh sách không phủ tới đó thì không biết. ``bucket``: ``all`` (mọi yếu tố ở điểm epoch), ``some``, ``none`` hoặc ``unknown`` (có yếu tố không biết). ``missed``: các yếu tố ở điểm
    epoch mà DE (``used``, đọc từ comment) lại dùng nến khác nến epoch (nến epoch về trễ hơn cửa sổ chờ: theo thiết kế). ``series``: từng yếu tố (``tên@khung``) có ở điểm epoch không (để hiện ở bảng chi tiết)."""
    points: list[bool] = []
    missed: list[str] = []
    series: list[dict[str, Any]] = []
    for ref in refs:
        closes = stamps.get(ref.timeframe, {})
        if not closes or close - ref.length < min(closes):
            return {"bucket": "unknown", "missed": [], "series": []}
        reference = rules.trend_reference(closes, close)
        points.append(reference.epoch is not None)
        series.append({"name": f"{ref.name}@{ref.timeframe}", "atEpoch": reference.epoch is not None})
        if reference.epoch is not None and ref.name in used and used[ref.name][1] != reference.epoch:
            missed.append(f"{ref.name}@{ref.timeframe}")
    bucket = "all" if all(points) else "some" if any(points) else "none"
    return {"bucket": bucket, "missed": missed, "series": series}


@dataclass(frozen=True)
class OrderRow:
    """Một dòng của sổ lệnh OE cho MỘT tín hiệu ở MỘT tài khoản: ``created`` là giờ tạo lệnh sớm nhất của các chân (Unix giây; None nếu dòng không có giờ), ``statuses`` là trạng thái các chân, ``group_id`` là ``clientOrderId``
    của DE mà OE ghi lại."""

    account: str
    group_id: str
    created: float | None
    statuses: tuple[str, ...]
    holds_until: float | None = None


def order_row(account: str, fields: Mapping[str, str]) -> OrderRow:
    """``OrderRow`` từ HASH của sổ lệnh OE (field ``Lk_created_at`` ISO có múi giờ, ``Lk_status``, ``group_id``). ``holds_until`` là lúc nhóm lệnh này thôi giữ vị thế: vô hạn nếu còn chân đang mở (``FILLED``), bằng
    giờ cập nhật muộn nhất của các chân ``CLOSED`` nếu đã đóng hết (giờ cập nhật cuối của chân đã đóng là giờ đóng), None nếu chưa từng có vị thế (chân bị từ chối, huỷ hoặc hết hạn)."""
    created = []
    for name, value in fields.items():
        if _LEG_CREATED.match(name) and value:
            try:
                created.append(rules.epoch_seconds(value))
            except (ValueError, TypeError):
                continue
    legs = sorted((int(match.group(1)), str(value)) for name, value in fields.items() if (match := _LEG_STATUS.match(name)))
    closed = []
    for number, status in legs:
        if status == "CLOSED" and fields.get(f"L{number}_updated_at"):
            try:
                closed.append(rules.epoch_seconds(fields[f"L{number}_updated_at"]))
            except (ValueError, TypeError):
                continue
    holds_until = float("inf") if any(status == "FILLED" for _, status in legs) else max(closed, default=None)
    return OrderRow(account, str(fields.get("group_id", "")), min(created, default=None), tuple(status for _, status in legs), holds_until)


def positions_at(side: str, at: float, earlier: Sequence[tuple[str, Mapping[str, OrderRow]]]) -> tuple[int, int, int]:
    """Vị thế OE đang giữ ở kênh lúc ``at`` (Unix giây), cho một tín hiệu mới chiều ``side``: ``(đang đặt lệnh, giữ vị thế cùng chiều, giữ vị thế ngược chiều)`` tính theo tài khoản. ``earlier`` là các tín hiệu cũ hơn
    của CÙNG kênh (chiến lược, symbol, khung), tăng dần: (chiều, dòng lệnh theo tài khoản). Tài khoản đang đặt lệnh trên kênh = các tài khoản có lệnh ở tín hiệu gần nhất còn có lệnh. Một tài khoản giữ vị thế khi một
    nhóm lệnh cũ của nó còn mở lúc ``at`` (``OrderRow.holds_until``); có cả hai chiều thì tính cùng chiều."""
    latest = next((orders for _, orders in reversed(earlier) if orders), None)
    if not latest:
        return 0, 0, 0
    same = opposite = 0
    for account in latest:
        held = [past_side for past_side, orders in earlier if (row := orders.get(account)) is not None and row.holds_until is not None and row.holds_until > at]
        if side in held:
            same += 1
        elif held:
            opposite += 1
    return len(latest), same, opposite


def holds_same_direction(side: str, at: float, earlier: Sequence[tuple[str, Mapping[str, OrderRow]]]) -> bool:
    """OE đã có vị thế MỞ cùng chiều ``side`` ở kênh này lúc ``at`` ở MỌI tài khoản đang đặt lệnh trên kênh, nên không đặt thêm (``positions_at``)? Luật của OE (đọc mã OE 22/11): đã có chân cùng chiều ở kênh thì bỏ tín
    hiệu, không ghi gì ở sổ lệnh."""
    active, same, _ = positions_at(side, at, earlier)
    return active > 0 and same == active


def oe_verdict(
    published_at: float | None, valid_from: float, expires: float | None, orders: Sequence[OrderRow], *, now: float, follows: bool, client_order_id: str, held: bool = False, closed: bool = False
) -> dict[str, Any]:  # fmt: skip
    """Phán quyết cho MỘT tín hiệu cuối: ``notFollowed`` (OE không có lệnh nào cho chiến lược này: không nghe kênh của nó), ``closed`` (không có lệnh và lịch của MỌI tài khoản đều nói thị trường đang đóng lúc đó: OE kiểm giờ trước tiên), ``held`` (không có lệnh vì OE đã có vị thế mở cùng chiều ở kênh: luật của OE, ``holds_same_direction``),
    ``waiting`` (chưa có lệnh nhưng còn mới), ``missing`` (không có dòng nào ở sổ lệnh),
    ``early`` (lệnh tạo trước lúc tín hiệu có, quá mức lệch đồng hồ cho phép), ``expired`` (lệnh tạo sau hạn hiệu lực), ``late`` (chậm hơn ``OE_ON_TIME_SECONDS`` sau lúc DE ghi) hoặc ``onTime``.
    Với nhiều tài khoản, xét tài khoản đặt CHẬM nhất (mọi lệnh đã đặt đều phải đúng lúc). ``base`` là lúc DE ghi tín hiệu (không biết thì lấy giờ đóng nến). ``idMismatch``: dòng OE ghi ``group_id`` khác ``clientOrderId``."""
    base = valid_from if published_at is None else published_at
    placed = [row for row in orders if row.created is not None]
    mismatch = any(row.group_id != client_order_id for row in orders)
    common = {"accounts": len(orders), "idMismatch": mismatch, "first": None, "last": None, "firstDelay": None, "lastDelay": None, "statuses": [status for row in orders for status in row.statuses]}
    if not orders and not follows:
        return {**common, "state": "notFollowed"}
    if not placed and closed:
        return {**common, "state": "closed"}
    if not placed and held:
        return {**common, "state": "held"}
    if not placed:
        recent = now - base <= OE_ON_TIME_SECONDS + OE_WAITING_GRACE_SECONDS
        return {**common, "state": "waiting" if recent else "missing"}
    first, last = min(row.created for row in placed if row.created is not None), max(row.created for row in placed if row.created is not None)
    common.update({"first": first, "last": last, "firstDelay": first - base, "lastDelay": last - base})
    if first < valid_from - OE_CLOCK_SKEW_SECONDS:
        state = "early"
    elif expires is not None and last > expires:
        state = "expired"
    elif last - base > OE_ON_TIME_SECONDS:
        state = "late"
    else:
        state = "onTime"
    return {**common, "state": state}


# -- đọc Redis (chỉ lệnh đọc) --------------------------------------------------------------------------------------------------------------------


def read_accounts(ledger: redis.Redis) -> tuple[list[str], int]:
    """Các tài khoản có sổ lệnh OE (``L_OE_{TÀI KHOẢN}_META``) đúng khuôn ``OE_LEDGER_SCHEMA``, và số tài khoản bị bỏ vì khuôn khác (không đọc được các field)."""
    suffix = "_META"
    names = sorted(key[len(OE_LEDGER_PREFIX) + 1 : -len(suffix)] for key in ledger.scan_iter(match=f"{OE_LEDGER_PREFIX}_*{suffix}", count=1000))
    if not names:
        return [], 0
    pipe = ledger.pipeline(transaction=False)
    for name in names:
        pipe.hmget(f"{OE_LEDGER_PREFIX}_{name}{suffix}", "schema")
    schemas = pipe.execute()
    kept = [name for name, (schema,) in zip(names, schemas, strict=True) if schema == OE_LEDGER_SCHEMA]
    return kept, len(names) - len(kept)


def read_orders(ledger: redis.Redis, accounts: Sequence[str], rows: Sequence[tuple[str, str, str, str]]) -> dict[tuple[str, str, str, str], list[OrderRow]]:
    """Dòng sổ lệnh OE của từng tín hiệu: ``rows`` là (token chiến lược, symbol, khung, mốc nến phát); mỗi tài khoản một HASH ``L_OE_{TÀI KHOẢN}_{TOKEN}_{SYMBOL}_{KHUNG}:{mốc}``. Không có HASH thì không có dòng."""
    if not accounts or not rows:
        return {row: [] for row in rows}
    pipe = ledger.pipeline(transaction=False)
    keys = [(row, account) for row in rows for account in accounts]
    for (token, symbol, frame, stamp), account in keys:
        pipe.hgetall(f"{OE_LEDGER_PREFIX}_{account}_{token}_{symbol}_{frame}:{stamp}")
    found: dict[tuple[str, str, str, str], list[OrderRow]] = {row: [] for row in rows}
    for (row, account), fields in zip(keys, pipe.execute(), strict=True):
        if fields:
            found[row].append(order_row(account, fields))
    return found




# -- tính lại từ nến Core --------------------------------------------------------------------------------------------------------------------------


class _Loader:
    """Đọc nến Core và tính lại hướng yếu tố trend, mỗi (symbol, khung) và mỗi (symbol, yếu tố) đúng MỘT lần trong một lần dựng trang (nhiều profile dùng chung một khung)."""

    def __init__(self, ctx: chart_data.Context) -> None:
        self.ctx = ctx
        self.client = ctx.connect(ctx.plan.source.endpoint, ctx.plan.source.db)
        self._candles: dict[tuple[str, str], pd.DataFrame] = {}
        self._bias: dict[tuple[str, str, str], pd.DataFrame | None] = {}
        self._calendars: dict[str, Calendars] = {}

    def calendars(self, symbol: str, now: float) -> Calendars:
        """Lịch giao dịch OE ghi cho ``symbol`` (đọc một lần trong một lần dựng trang)."""
        if symbol not in self._calendars:
            self._calendars[symbol] = audit_data.symbol_calendars(self.ctx, symbol, now)
        return self._calendars[symbol]

    def candles(self, symbol: str, frame: str) -> pd.DataFrame:
        if (symbol, frame) not in self._candles:
            source = self.ctx.plan.source
            self._candles[(symbol, frame)] = read_candles(self.client, symbol=symbol, timeframe=frame, key_prefix=source.key_prefix, snapshot_bars=chart_data.READ_BARS)
        return self._candles[(symbol, frame)]

    def closes(self, symbol: str, frame: str) -> pd.Series:
        """Giờ đóng của từng nến Core ở một cặp, đúng cái DE đã dùng (``audit_data.candle_closes``); cùng chỉ số với ``candles``."""
        return audit_data.candle_closes(self.candles(symbol, frame), configuration.timeframe_duration(frame))

    def bars(self, symbol: str, frame: str) -> dict[pd.Timestamp, pd.Timestamp]:
        """Giờ MỞ thành giờ ĐÓNG của mọi nến Core ở một cặp, tăng dần."""
        return dict(zip(self.candles(symbol, frame)["bartime"], self.closes(symbol, frame), strict=True))

    def bias(self, symbol: str, ref: TrendRef) -> pd.DataFrame | None:
        """Hướng của yếu tố trend tính lại từ nến Core bằng ``bias_*`` của engine (``audit_rules.replay_bias``), chỉ các dòng đã ấm (sau số nến warm-up của yếu tố); None nếu chưa đủ nến."""
        cache_key = (symbol, ref.name, ref.timeframe)
        if cache_key not in self._bias:
            candles, factor = self.candles(symbol, ref.timeframe), self.ctx.plan.trend(ref.name, symbol, ref.timeframe)
            self._bias[cache_key] = rules.replay_bias(factor.function, factor.params, candles, self.closes(symbol, ref.timeframe)).iloc[factor.warmup_bars :].reset_index(drop=True) if len(candles) > factor.warmup_bars else None
        return self._bias[cache_key]


@dataclass
class _Replay:
    """Tín hiệu thô tính lại từ nến Core cho một ô: ``raw`` (chỉ các nến đã ấm), bảng nến trigger, ``coverage`` (giờ mở nến trigger đầu tiên mà chiến lược và mọi yếu tố trend đều đã ấm: sớm hơn đó không đếm được)."""

    candles: pd.DataFrame
    raw: pd.DataFrame
    coverage: pd.Timestamp


def _replay(ctx: chart_data.Context, loader: _Loader, strategy: configuration.Strategy, profile: configuration.Profile, symbol: str, refs: Sequence[TrendRef], length: pd.Timedelta) -> _Replay | None:
    """Tính lại tín hiệu thô (``detect`` của engine) trên nến Core đã đọc (tối đa ``READ_BARS`` nến). Nến đầu tiên đủ ấm: sau số nến warm-up của chiến lược, và khi nến trend đầu tiên sau warm-up của từng yếu tố đã đóng.
    Chưa đủ nến để ấm chiến lược hoặc một yếu tố thì None."""
    candles = loader.candles(symbol, profile.trigger)
    if len(candles) <= profile.warmup_bars:
        return None
    trend_from = pd.Timestamp.min
    for ref in refs:
        trend_candles, factor = loader.candles(symbol, ref.timeframe), ctx.plan.trend(ref.name, symbol, ref.timeframe)
        if len(trend_candles) <= factor.warmup_bars:
            return None
        trend_from = max(trend_from, pd.Timestamp(loader.closes(symbol, ref.timeframe).iloc[factor.warmup_bars]))
    coverage = max(pd.Timestamp(candles["bartime"].iloc[profile.warmup_bars]), trend_from - length)
    raw = rules.replay_raw(strategy.detect, profile.params, candles, loader.closes(symbol, profile.trigger))
    return _Replay(candles, raw.loc[raw["bartime"] >= coverage].reset_index(drop=True), coverage)


# -- gom số liệu theo ô (chiến lược.profile x symbol) ----------------------------------------------------------------------------------------------


@dataclass(eq=False)
class _Final:
    """Một tín hiệu cuối trong cửa sổ đếm: ``stamp`` là giờ mở nến phát (mốc ở ``{final_signal}_*``), ``used`` là nến trend DE đã dùng (đọc từ comment), ``epoch`` và ``oe`` là kết quả hai phép kiểm sau này."""

    key: str
    label: str
    name: str
    symbol: str
    frame: str
    stamp: str
    side: str
    length: pd.Timedelta
    used: dict[str, tuple[str, pd.Timestamp]]
    client_id: str
    valid_from: float
    expires: float | None
    published_at: float | None
    refs: list[TrendRef]
    anchor: pd.Timestamp
    shift: int | None
    counted: bool = True  # False: tín hiệu cuối cũ hơn cửa sổ đếm, chỉ để biết vị thế OE đang mở lúc đó
    epoch: dict[str, Any] | None = None
    oe: dict[str, Any] | None = None
    window: Verdict | None = None  # quy chuẩn giờ giao dịch áp vào lúc vào lệnh của tín hiệu này
    context: dict[str, Any] | None = None  # chỉ với tín hiệu không lệnh: tín hiệu gần nhất của kênh có lệnh, và số tài khoản đang giữ vị thế cùng chiều / ngược chiều (để giải thích vì sao FAIL)


@dataclass
class _Record:
    """Một dòng của bảng chi tiết, trước khi có kết quả epoch và OE: tín hiệu thô (``raw_bar``, None nếu tín hiệu cuối không nối được với tín hiệu thô nào), số phận của nó và tín hiệu cuối nếu có."""

    view: str
    symbol: str
    frame: str
    raw_bar: pd.Timestamp | None
    side: str
    fate: str
    final: _Final | None
    refs: list[TrendRef]
    length: pd.Timedelta
    epoch: dict[str, Any] | None = None  # epoch của chính NẾN THÔ (không phải nến phát): để tô sáng và lọc cả tín hiệu không được phát


@dataclass
class _Cell:
    """Số liệu của MỘT ô: ``start`` là giờ bắt đầu đếm thật của ô (muộn hơn cửa sổ nếu nến Core không đủ để tính lại), số tín hiệu thô, số phận từng cái, các tín hiệu cuối, số tín hiệu cuối không nối được với
    tín hiệu thô, và các mục cần xem."""

    start: pd.Timestamp
    raw: int
    reasons: Counter[str]
    finals: list[_Final]
    orphans: int
    items: list[dict[str, str]]
    records: list[_Record]


class _Counters:
    """Số đếm của một nhóm (cả hệ thống, một profile hoặc một symbol)."""

    def __init__(self) -> None:
        self.raw = 0
        self.published = 0
        self.reasons: Counter[str] = Counter()
        self.epoch: Counter[str] = Counter()
        self.missed = 0
        self.oe: Counter[str] = Counter()
        self.cross: Counter[tuple[str, str]] = Counter()  # (nhóm epoch, phán quyết OE)

    def add_cell(self, cell: _Cell) -> None:
        self.raw += cell.raw
        self.reasons.update(cell.reasons)

    def add_final(self, final: _Final) -> None:
        assert final.epoch is not None and final.oe is not None
        self.published += 1
        self.epoch[final.epoch["bucket"]] += 1
        self.missed += 1 if final.epoch["missed"] else 0
        self.oe[final.oe["state"]] += 1
        self.cross[(final.epoch["bucket"], final.oe["state"])] += 1

    def to_json(self) -> dict[str, Any]:
        return {
            "raw": self.raw, "published": self.published, "reasons": {key: self.reasons.get(key, 0) for key in REASON_ORDER}, "epoch": {key: self.epoch.get(key, 0) for key in EPOCH_BUCKETS},
            "epochMissed": self.missed, "oe": {key: self.oe.get(key, 0) for key in OE_STATES},
            "epochOe": {bucket: {state: self.cross.get((bucket, state), 0) for state in OE_STATES} for bucket in EPOCH_BUCKETS},
        }  # fmt: skip


def _item(level: str, where: str, when: str, text: str, why: str = "") -> dict[str, str]:
    """Một mục ở "Things to look at": ``text`` nói chuyện gì xảy ra, ``why`` nói VÌ SAO nó bị xếp mức này (FAIL, CHECK hoặc NOTE)."""
    return {"level": level, "where": where, "time": when, "text": text, "why": why}


def _late_epoch(loader: _Loader, symbol: str, trigger: str, fire: pd.Timestamp, refs: Sequence[TrendRef], wait: float) -> bool:
    """Có yếu tố nào có nến trend ở điểm epoch của nến phát ``fire`` mà Core ghi nó muộn hơn ``wait`` giây sau khi Core ghi nến trigger không (khi đó DE bỏ tín hiệu thô theo luật, CLAUDE.md mục 4.3 luật 5)?"""
    source = loader.ctx.plan.source
    close = fire + configuration.timeframe_duration(trigger)
    stamp = fire.strftime(STAMP_FORMAT)
    trigger_tmu = audit_data.read_candle_meta(loader.client, key_prefix=source.key_prefix, symbol=symbol, frame=trigger, stamps=[stamp]).get(stamp, (None, None))[0]
    if trigger_tmu is None:
        return False
    for ref in refs:
        epoch = rules.trend_reference(loader.bars(symbol, ref.timeframe), close).epoch
        if epoch is None:
            continue
        epoch_stamp = epoch.strftime(STAMP_FORMAT)
        arrived = audit_data.read_candle_meta(loader.client, key_prefix=source.key_prefix, symbol=symbol, frame=ref.timeframe, stamps=[epoch_stamp]).get(epoch_stamp, (None, None))[0]
        if arrived is not None and arrived - trigger_tmu > wait:
            return True
    return False


def _fates(
    loader: _Loader, replay: _Replay | None, name: str, strategy: configuration.Strategy, profile: configuration.Profile, symbol: str, refs: Sequence[TrendRef], bars: Sequence[pd.Timestamp], now: float
) -> tuple[dict[pd.Timestamp, str], list[dict[str, str]]]:  # fmt: skip
    """Số phận của các tín hiệu thô ``bars`` (giờ mở nến) mà DE không phát, kèm các mục cần xem. Tín hiệu còn mới (DE còn có thể chờ nến trend hoặc dời nến) là ``PENDING``; các tín hiệu cũ hơn được xét lại
    bằng ``classify_unpublished`` trên dữ liệu đã tính lại. Không tính lại được (thiếu nến) thì ``TOO_OLD``."""
    length = configuration.timeframe_duration(profile.trigger)
    wait = float(profile.trend_wait_seconds)
    horizon = pd.Timedelta(seconds=wait + rules.PENDING_GRACE_SECONDS) + (profile.max_shift_bars + 1) * length  # nến có thể dời tới ``max_shift_bars`` nến, rồi còn một cửa sổ chờ
    fates: dict[pd.Timestamp, str] = {}
    settled: list[pd.Timestamp] = []
    for bar in bars:
        if now < rules.epoch_seconds(bar + horizon):
            fates[bar] = PENDING
        else:
            settled.append(bar)
    items: list[dict[str, str]] = []
    if not settled:
        return fates, items
    if replay is None:
        fates.update(dict.fromkeys(settled, TOO_OLD))
        return fates, items
    trends = {ref.name: loader.bias(symbol, ref) for ref in refs}
    registration = register(name, [symbol], profile.trigger, length, refs)[0]
    found = classify_unpublished(
        settled, replay.raw, replay.candles, {key: frame for key, frame in trends.items() if frame is not None}, registration, max_shift_bars=profile.max_shift_bars, atr_period=profile.atr_period,
        stop_entry=profile.order_type == "STOP",
    )
    where = f"{chart_data.view_label(name, strategy, profile)} {symbol}"
    rule = loader.ctx.plan.trading_hours.rule
    for bar, (code, fire) in found.items():
        if code == UNEXPLAINED and fire is not None:
            if rule.enforce and loader.calendars(symbol, now).judge(audit_data.entry_time(fire, length), rule).state == OUTSIDE:
                code = TRADING_HOUR
            elif _late_epoch(loader, symbol, profile.trigger, fire, refs, wait):
                code = LATE_EPOCH
            else:
                items.append(
                    _item(
                        "warn", where, bar.strftime(STAMP_FORMAT), f"The rule would publish this raw signal at the {fire:%H:%M} candle, but DE did not, and no late trend candle explains it.",
                        "Why CHECK: the decision rule, run again with every trend candle in place, publishes this signal. DE did not, and a trend candle that came late does not explain it. Compare it on the Audit page for this strategy and symbol.",
                    )
                )
        fates[bar] = code
    return fates, items


def _read_cell(
    ctx: chart_data.Context, loader: _Loader, key: str, name: str, strategy: configuration.Strategy, profile: configuration.Profile, symbol: str, start: pd.Timestamp, now: float, clock: Clock
) -> _Cell:  # fmt: skip
    """Tín hiệu thô (tính lại từ nến Core) và tín hiệu cuối (đã lưu) của một ô, từ ``start`` trở đi (hoặc từ khi nến Core đủ để tính lại, nếu muộn hơn), nối với nhau bằng gốc đọc từ comment của tín hiệu cuối:
    một tín hiệu thô là "được phát" khi có tín hiệu cuối cùng nến gốc và cùng hướng. Không tính lại được thì dùng kết quả thô đã lưu (chỉ ``snapshot_bars`` nến cuối)."""
    plan = ctx.plan
    output = ctx.connect(plan.output, plan.output["db"])
    length = configuration.timeframe_duration(profile.trigger)
    label = chart_data.view_label(name, strategy, profile)
    refs = [TrendRef(factor, frame, configuration.timeframe_duration(frame)) for factor, frame in profile.trends]
    replay = _replay(ctx, loader, strategy, profile, symbol, refs, length)
    if replay is not None:
        start = max(start, replay.coverage)
        raw = replay.raw
    else:
        raw = read_module(output, symbol=symbol, timeframe=profile.trigger, module=module_token(name), key_prefix=plan.output["strategy_prefix"], snapshot_bars=plan.snapshot_bars, cfg=plan.cfg_of(symbol, profile.trigger, name))
    raw_bars: dict[pd.Timestamp, int] = {}
    if "signal" in raw.columns:
        for opened, value in zip(raw["bartime"], raw["signal"], strict=True):
            if np.isfinite(value) and value != 0 and pd.Timestamp(opened) + length >= start:
                raw_bars[pd.Timestamp(opened)] = 1 if value > 0 else -1
    rows = chart_data.read_signals(output, key_prefix=plan.output["signal_prefix"], symbol=symbol, timeframe=profile.trigger, strategy=name, side_codes=plan.output["side_codes"])
    final_key = pair_list_key(plan.output["signal_prefix"], symbol, profile.trigger, module_token(name))
    written = audit_data.read_written(output, final_key, [stamp for stamp, _ in rows], (plan.output["retention_seconds"],), clock)
    finals: list[_Final] = []
    matched: dict[pd.Timestamp, _Final] = {}
    orphan_finals: list[_Final] = []
    for stamp, fields in rows:
        opened = pd.Timestamp(stamp)
        comment = str(fields.get("comment", ""))
        origin = chart_data.origin_from_comment(comment, opened)
        anchor = opened if origin is None else origin.bar
        side = str(fields["tradeSide"])  # read_signals already turned the stored number into BUY or SELL
        try:
            expires: float | None = float(fields["expirationTimestamp"])
        except (KeyError, ValueError):
            expires = None
        final = _Final(
            key, label, name, symbol, profile.trigger, stamp, side, length, rules.used_trend_bars(comment), str(fields.get("clientOrderId", "")), rules.epoch_seconds(fields.get("valid_from") or opened + length), expires,
            written.get(stamp), refs, anchor, None if origin is None else origin.shift, counted=anchor + length >= start,
        )  # fmt: skip
        finals.append(final)
        if not final.counted:
            continue
        if raw_bars.get(anchor) == (1 if side == "BUY" else -1):
            matched[anchor] = final
        else:
            orphan_finals.append(final)  # tín hiệu cuối không có tín hiệu thô tương ứng (comment kiểu cũ, hoặc tính lại ra khác kết quả DE đã lưu: xem trang Audit)
    unpublished = sorted(bar for bar in raw_bars if bar not in matched)
    reasons: Counter[str] = Counter({PUBLISHED: len(raw_bars) - len(unpublished)})
    items: list[dict[str, str]] = []
    fates: dict[pd.Timestamp, str] = {}
    if unpublished:
        fates, items = _fates(loader, replay, name, strategy, profile, symbol, refs, unpublished, now)
        reasons.update(fates.values())
    records = [_Record(label, symbol, profile.trigger, bar, "BUY" if side > 0 else "SELL", PUBLISHED if bar in matched else fates[bar], matched.get(bar), refs, length) for bar, side in raw_bars.items()]
    records += [_Record(label, symbol, profile.trigger, None, final.side, "orphan", final, refs, length) for final in orphan_finals]
    return _Cell(start, len(raw_bars), reasons, finals, len(orphan_finals), items, records)


def _why_missing(final: _Final) -> str:
    """Vì sao một tín hiệu không có lệnh bị xếp FAIL: OE vẫn đặt lệnh cho chiến lược này, và các vị thế đang mở (nếu có) không giải thích được việc OE bỏ qua."""
    context = final.context or {}
    last = context.get("last")
    opener = (
        f"OE normally orders this strategy: it placed orders for the previous signal on this channel ({last['stamp'][5:16]} {last['side']}, {last['accounts']} account(s))."
        if last
        else "OE has ordered other signals of this strategy, but none before this one on this channel."
    )
    active, same, opposite = context.get("active", 0), context.get("same", 0), context.get("opposite", 0)
    other = "SELL" if final.side == "BUY" else "BUY"
    parts = []
    if active:
        if same:
            parts.append(f"{same} of {active} account(s) still held a {final.side} position, so they could skip.")
        if opposite:
            parts.append(f"{opposite} of {active} account(s) still held an opposite {other} position. OE should have closed it and opened a {final.side}.")
        if active - same - opposite:
            parts.append(f"{active - same - opposite} of {active} account(s) held no position, so OE should have opened one.")
    else:
        parts.append("No position was open on this channel, so OE should have opened one.")
    if context.get("calendars"):
        parts.append(f"The calendar of {context.get('shut', 0)} of {context['calendars']} account(s) says the market was closed then.")
    return " ".join(["Why FAIL:", opener, *parts, "The ledger has no order for this signal at any account."])


def _final_items(final: _Final) -> list[dict[str, str]]:
    """Các mục cần xem của một tín hiệu cuối, mỗi mục kèm lý do vì sao xếp mức đó: lệnh OE thiếu, chậm, quá hạn, sớm bất thường, lệch mã lệnh; nến epoch DE bỏ lỡ vì về trễ (chỉ thông tin)."""
    assert final.oe is not None and final.epoch is not None
    where, items, state = f"{final.label} {final.symbol}", [], final.oe["state"]
    if state == "missing":
        items.append(_item("bad", where, final.stamp, f"{final.side} was published, but the OE ledger has no order for it.", _why_missing(final)))
    elif state == "late":
        items.append(
            _item(
                "warn", where, final.stamp, f"{final.side}: the OE order came {final.oe['lastDelay']:.1f} s after DE published it (the limit is {OE_ON_TIME_SECONDS:g} s).",
                f"Why CHECK: the order exists, so OE did act. But OE should order within {OE_ON_TIME_SECONDS:g} s, while the signal is fresh. The first account ordered after {final.oe['firstDelay']:.1f} s and the slowest after {final.oe['lastDelay']:.1f} s.",
            )
        )
    elif state == "expired":
        items.append(
            _item(
                "bad", where, final.stamp, f"{final.side}: the OE order was created after the signal had expired.",
                "Why FAIL: a signal is only valid until its expiry time. An order made after that is no longer the order DE asked for.",
            )
        )
    elif state == "early":
        items.append(
            _item(
                "bad", where, final.stamp, f"{final.side}: the OE order is dated before DE published the signal. Check the clocks.",
                "Why FAIL: an order cannot exist before DE publishes the signal. The two machines probably have different clocks, or the ledger row belongs to another signal.",
            )
        )
    if final.oe["idMismatch"]:
        items.append(
            _item(
                "bad", where, final.stamp, f"{final.side}: the OE ledger names a different order id than DE published.",
                "Why FAIL: OE links an order to a signal by this order id. A different id means the row may belong to another signal, so the match is not safe.",
            )
        )
    if final.epoch["missed"]:
        items.append(
            _item(
                "info", where, final.stamp,
                f"{final.side}: a trend candle closed at the same moment ({', '.join(final.epoch['missed'])}) but DE used an older one, because that candle came after the wait window. This is by design.",
                "Why NOTE: DE waits a fixed time for a trend candle and never guesses. This candle came after that time, so DE used the latest closed one. Nothing is wrong.",
            )
        )
    return items


def _moment(value: float | None) -> str | None:
    """Giờ UTC tới mili giây (``YYYY-MM-DD HH:MM:SS.mmm``) của một mốc Unix giây, để so với dấu giờ ở log và ở sổ lệnh."""
    return None if value is None else pd.Timestamp(value, unit="s").strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _row(record: _Record) -> dict[str, Any]:
    """Một dòng của bảng chi tiết (mỗi tín hiệu thô một dòng, kèm tín hiệu cuối, epoch và lệnh OE nếu có): mọi giờ là UTC."""
    final = record.final
    row: dict[str, Any] = {
        "view": record.view, "symbol": record.symbol, "frame": record.frame, "side": record.side, "rawBar": None if record.raw_bar is None else record.raw_bar.strftime(STAMP_FORMAT), "result": record.fate,
        "rawEpoch": None if record.epoch is None else record.epoch["bucket"], "rawSeries": [] if record.epoch is None else record.epoch["series"], "finalBar": None, "shift": None, "savedAt": None, "window": None, "windowWhy": "", "epoch": None, "series": [], "oe": None, "oeFirst": None, "oeFirstDelay": None, "oeLastDelay": None, "accounts": 0, "statuses": "",
    }  # fmt: skip
    if final is not None and final.epoch is not None and final.oe is not None:
        legs = Counter(final.oe["statuses"])
        row.update(
            {
                "finalBar": final.stamp, "shift": final.shift, "savedAt": _moment(final.published_at), "epoch": final.epoch["bucket"], "series": final.epoch["series"], "oe": final.oe["state"],
                "oeFirst": _moment(final.oe["first"]), "oeFirstDelay": final.oe["firstDelay"], "oeLastDelay": final.oe["lastDelay"], "accounts": final.oe["accounts"],
                "statuses": " · ".join(f"{status} {count}" for status, count in sorted(legs.items())),
                "window": None if final.window is None else final.window.state, "windowWhy": "" if final.window is None else "; ".join(final.window.blocking),
            }
        )
    return row


def _hours(loader: _Loader, plan: configuration.Plan, finals: Sequence[_Final], symbols: Sequence[str], now: float) -> dict[str, Any]:
    """Quy chuẩn giờ giao dịch áp vào các tín hiệu cuối đã đếm, theo symbol: số lịch OE đang ghi (dùng được và bị bỏ qua) và số tín hiệu trong giờ, ngoài giờ, không biết."""
    rule = plan.trading_hours.rule
    counts: dict[str, Counter[str]] = {symbol: Counter() for symbol in symbols}
    for final in finals:
        assert final.window is not None
        counts[final.symbol][final.window.state] += 1
    rows = []
    for symbol in symbols:
        calendars = loader.calendars(symbol, now)
        rows.append(
            {"symbol": symbol, "accounts": len(calendars.usable), "ignored": len(calendars.ignored), "inside": counts[symbol][ALLOWED], "outside": counts[symbol][OUTSIDE], "unknown": counts[symbol][UNKNOWN]}
        )  # fmt: skip
    return {
        "enforce": rule.enforce, "openMarginSeconds": int(rule.open_margin.total_seconds()), "closeMarginSeconds": int(rule.close_margin.total_seconds()), "symbols": rows,
        **{key: sum(row[key] for row in rows) for key in ("inside", "outside", "unknown")},
    }  # fmt: skip


def build_stats(ctx: chart_data.Context, *, clock: Clock | None = None, log_dir: Path | None = None) -> dict[str, Any]:
    """Dữ liệu của TRANG THỐNG KÊ: phễu bốn bước cho cả hệ thống, theo profile và theo symbol; số phận của các tín hiệu thô không được phát; epoch; sổ lệnh OE; và các ca cần xem. Chỉ đọc Redis."""
    plan = ctx.plan
    clock = time.time if clock is None else clock
    now = clock()
    window = counting_window(now, config_loaded_at(ctx.version, log_dir), plan.output["retention_seconds"])
    start: pd.Timestamp = window["start"]
    loader = _Loader(ctx)
    total = _Counters()
    by_profile: dict[str, _Counters] = {}
    by_symbol: dict[str, _Counters] = {}
    labels: dict[str, str] = {}
    cells: list[tuple[str, str, _Cell]] = []
    for key, (name, strategy, profile) in chart_data.views(plan).items():
        labels[key] = chart_data.view_label(name, strategy, profile)
        by_profile[key] = _Counters()
        for symbol in profile.symbols:
            by_symbol.setdefault(symbol, _Counters())
            cells.append((key, symbol, _read_cell(ctx, loader, key, name, strategy, chart_data.profile_of(strategy, profile, symbol), symbol, start, now, clock)))
    everything = [final for _, _, cell in cells for final in cell.finals]  # cả tín hiệu cuối cũ hơn cửa sổ đếm: chúng có thể còn đang giữ vị thế ở OE
    finals = [final for final in everything if final.counted]

    # epoch: nến trigger của tín hiệu cuối đóng lúc ``Ce`` có nến trend nào đóng đúng ``Ce`` không, theo danh sách nến trend của Core
    for final in finals:
        final.epoch = epoch_summary(pd.Timestamp(final.stamp) + final.length, final.refs, {ref.timeframe: loader.bars(final.symbol, ref.timeframe) for ref in final.refs}, final.used)

    for _, _, cell in cells:
        for record in cell.records:
            if record.raw_bar is not None:
                record.epoch = epoch_summary(record.raw_bar + record.length, record.refs, {ref.timeframe: loader.bars(record.symbol, ref.timeframe) for ref in record.refs}, {})

    # sổ lệnh OE (db3)
    ledger = ctx.connect(plan.output, OE_LEDGER_DB)
    accounts, ignored = read_accounts(ledger)
    ids = {final: (module_token(final.name), final.symbol, final.frame, final.stamp) for final in everything}
    orders = read_orders(ledger, accounts, list(ids.values()))
    follows = {final.name for final in finals if orders[ids[final]]}  # chỉ xét tín hiệu trong cửa sổ đếm: OE từng nghe một chiến lược rồi thôi (Combo trước 23/11) thì bây giờ không nghe nữa
    channels: dict[tuple[str, str, str], list[_Final]] = {}
    for final in sorted(everything, key=lambda item: item.stamp):
        channels.setdefault((final.name, final.symbol, final.frame), []).append(final)
    delays: list[float] = []
    slowest: list[float] = []
    statuses: Counter[str] = Counter()
    placed_accounts: set[str] = set()
    for final in finals:
        found = orders[ids[final]]
        earlier = [(past.side, {row.account: row for row in orders[ids[past]]}) for past in channels[(final.name, final.symbol, final.frame)] if past.stamp < final.stamp]
        at = final.valid_from if final.published_at is None else final.published_at
        held = not found and holds_same_direction(final.side, at, earlier)
        calendars = loader.calendars(final.symbol, now)
        final.window = calendars.judge(audit_data.utc_moment(final.valid_from), plan.trading_hours.rule)
        moment = audit_data.utc_moment(at)
        final.oe = oe_verdict(
            final.published_at, final.valid_from, final.expires, found, now=now, follows=final.name in follows, client_order_id=final.client_id, held=held, closed=not found and calendars.all_closed(moment)
        )  # fmt: skip
        if final.oe["state"] == "missing":
            last = next((past for past in reversed(channels[(final.name, final.symbol, final.frame)]) if past.stamp < final.stamp and orders[ids[past]]), None)
            active, same, opposite = positions_at(final.side, at, earlier)
            final.context = {
                "last": None if last is None else {"stamp": last.stamp, "side": last.side, "accounts": len(orders[ids[last]])}, "active": active, "same": same, "opposite": opposite,
                "calendars": len(calendars.usable), "shut": sum(1 for calendar in calendars.usable if closed_reason(calendar, moment) is not None),
            }  # fmt: skip
        placed_accounts |= {row.account for row in found}
        statuses.update(final.oe["statuses"])
        if final.oe["firstDelay"] is not None:
            delays.append(final.oe["firstDelay"])
            slowest.append(final.oe["lastDelay"])

    attention: list[dict[str, str]] = []
    for key, symbol, cell in cells:
        for group in (total, by_profile[key], by_symbol[symbol]):
            group.add_cell(cell)
        attention += cell.items
    for final in finals:
        for group in (total, by_profile[final.key], by_symbol[final.symbol]):
            group.add_final(final)
        attention += _final_items(final)
    attention.sort(key=lambda item: item["time"], reverse=True)
    attention.sort(key=lambda item: {"bad": 0, "warn": 1, "info": 2}[item["level"]])
    hours = _hours(loader, plan, finals, sorted(by_symbol), now)
    later = [(key, symbol, cell.start) for key, symbol, cell in cells if cell.start > start]
    rows = sorted((_row(record) for _, _, cell in cells for record in cell.records), key=lambda row: row["rawBar"] or row["finalBar"], reverse=True)
    return {
        "configVersion": ctx.version,
        "generatedAt": now,
        "window": {
            "from": start.strftime(STAMP_FORMAT), "loadedAt": None if window["loadedAt"] is None else window["loadedAt"].strftime(STAMP_FORMAT), "limited": window["limited"], "days": window["days"],
            "retentionDays": round(plan.output["retention_seconds"] / 86400, 1), "candlesKept": chart_data.READ_BARS,
            "laterStarts": [{"where": f"{labels[key]} {symbol}", "from": moment.strftime(STAMP_FORMAT)} for key, symbol, moment in sorted(later, key=lambda item: item[2], reverse=True)[:10]], "laterCount": len(later),
        },
        "total": total.to_json(),
        "profiles": [{"key": key, "label": labels[key], **by_profile[key].to_json()} for key in labels],
        "symbols": [{"key": symbol, "label": symbol, **by_symbol[symbol].to_json()} for symbol in sorted(by_symbol)],
        "reasonText": {code: {"title": REASON_TEXT[code][0], "text": REASON_TEXT[code][1]} for code in REASON_ORDER},
        "resultTitles": {**{code: REASON_TEXT[code][0] for code in REASON_ORDER}, "orphan": ORPHAN_TITLE},
        "epochText": {code: {"title": EPOCH_TEXT[code][0], "text": EPOCH_TEXT[code][1]} for code in EPOCH_BUCKETS},
        "oeText": {code: {"title": OE_TEXT[code][0], "text": OE_TEXT[code][1].format(seconds=OE_ON_TIME_SECONDS)} for code in OE_STATES},
        "oe": {
            "accounts": len(placed_accounts), "ledgerAccounts": len(accounts), "ignoredAccounts": ignored, "firstDelay": rules.reaction_stats(delays), "slowestDelay": rules.reaction_stats(slowest),
            "statuses": dict(statuses), "notFollowed": sorted({final.name for final in finals} - follows), "onTimeSeconds": OE_ON_TIME_SECONDS,
        },
        "hours": hours,
        "orphans": sum(cell.orphans for _, _, cell in cells),
        "attention": attention[:ATTENTION_MAX],
        "attentionCount": len(attention),
        "rows": rows[:ROWS_MAX],
        "rowCount": len(rows),
    }
