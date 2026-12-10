"""
Quy chuẩn GIỜ GIAO DỊCH: tín hiệu cuối chỉ được vào lệnh khi thị trường đã mở ít nhất ``open_margin`` và còn ít nhất ``close_margin`` trước lúc đóng.

Lịch do OE ghi từ cTrader ra Redis (mỗi symbol một HASH, mỗi tài khoản một field chứa một chuỗi JSON). Luật đóng/mở ở ``closed_reason`` TRÙNG luật OE đang dùng để bỏ tín hiệu (ctrader
transaction_spec.unavailable_reason), để DE và OE không bao giờ hiểu khác nhau cùng một lịch:
  * ``schedule`` là các đoạn mở ``[đầu, cuối)`` tính bằng giây kể từ CHỦ NHẬT 00:00 theo ``time_zone`` (giờ địa phương, nên tự theo giờ mùa hè/đông);
  * mỗi ngày lễ có múi giờ riêng, lặp hằng năm hoặc đúng một ngày; không khai đủ ``start_second`` và ``end_second`` thì nghỉ trọn ngày, khai đủ thì nghỉ trong ``[đầu, cuối)``.

"Đã mở đủ lâu và còn đủ lâu" nghĩa là thị trường mở LIÊN TỤC trên cả đoạn ``[lúc vào - open_margin, lúc vào + close_margin)``: nghỉ giữa ngày, cuối tuần và lễ đóng sớm đều tính; hai đoạn mở chạm nhau (qua nửa đêm hay
qua cuối tuần) là một đoạn liên tục. Nhiều tài khoản thì lấy lịch CHẶT NHẤT: một tài khoản chặn là chặn. Tài khoản không dùng được lịch (bản ghi hỏng, symbol bị khoá, không khai múi giờ, bản ghi cũ quá ``max_age``) không được tính;
không còn tài khoản nào thì kết luận là KHÔNG BIẾT (người gọi vẫn phát tín hiệu và cảnh báo).

Thuần: không đọc Redis, không ghi log, không import file nào trong src/.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

SCHEMA = 1  # khuôn bản ghi lịch OE ghi; khác số này thì bản ghi không dùng được
ALLOWED, OUTSIDE, UNKNOWN = "allowed", "outside", "unknown"
_STAMP = "%Y-%m-%d %H:%M:%S"
_DAY = 86400
_EPOCH_DAY = date(1970, 1, 1)


@dataclass(frozen=True)
class Rule:
    """Quy chuẩn đọc từ config ``trading_hours``: hai biên, tuổi tối đa của một bản ghi lịch, và ``enforce`` (True: chặn tín hiệu ngoài cửa sổ; False: chỉ ghi log, vẫn phát)."""

    open_margin: timedelta
    close_margin: timedelta
    max_age: timedelta
    enforce: bool


@dataclass(frozen=True)
class Holiday:
    name: str
    zone: ZoneInfo
    day: date
    recurring: bool
    start_second: int | None
    end_second: int | None


@dataclass(frozen=True)
class Calendar:
    """Lịch một symbol ở MỘT tài khoản. ``zone`` None = sàn không khai múi giờ."""

    account: str
    trading_mode: str
    zone: ZoneInfo | None
    schedule: tuple[tuple[int, int], ...]
    holidays: tuple[Holiday, ...]
    updated_at: datetime


@dataclass(frozen=True)
class Verdict:
    """Kết luận cho một lúc vào lệnh: ``state`` (ALLOWED / OUTSIDE / UNKNOWN), ``blocking`` (mỗi phần tử "tài khoản:lý do"), ``judged`` (số tài khoản được xét) và ``ignored`` ("tài khoản:vì sao không xét")."""

    state: str
    blocking: tuple[str, ...]
    judged: int
    ignored: tuple[str, ...]


# -- đọc bản ghi --------------------------------------------------------------------------------------------------------------------------------


def _field(record: Mapping[str, Any], key: str, kind: type) -> Any:
    value = record.get(key)
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ValueError(f"'{key}' must be {kind.__name__}")
    return value


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError) as exc:  # ZoneInfoNotFoundError là KeyError
        raise ValueError(f"unknown time zone '{name}'") from exc


def _second(record: Mapping[str, Any], key: str) -> int | None:
    return None if record.get(key) is None else _field(record, key, int)


def _holiday(item: Any) -> Holiday:
    if not isinstance(item, Mapping):
        raise ValueError("a holiday must be an object")  # noqa: TRY004 -- mọi bản ghi sai đều là MỘT kiểu lỗi
    return Holiday(
        name=_field(item, "name", str), zone=_zone(_field(item, "time_zone", str)), day=_EPOCH_DAY + timedelta(days=_field(item, "date_days", int)), recurring=_field(item, "recurring", bool),
        start_second=_second(item, "start_second"), end_second=_second(item, "end_second"),
    )


def parse_calendar(account: str, text: str) -> Calendar:
    """Đọc một bản ghi lịch (chuỗi JSON) của một tài khoản. Sai khuôn thì ValueError nêu chỗ sai."""
    record = json.loads(text)  # JSONDecodeError là ValueError
    if not isinstance(record, Mapping) or record.get("schema") != SCHEMA:
        raise ValueError(f"record must be an object with schema {SCHEMA}")
    intervals = []
    for pair in _field(record, "schedule", list):
        if not isinstance(pair, list) or len(pair) != 2 or any(not isinstance(value, int) or isinstance(value, bool) for value in pair) or not 0 <= pair[0] < pair[1]:
            raise ValueError("every schedule entry must be [startSecond, endSecond] with 0 <= start < end")
        intervals.append((pair[0], pair[1]))
    zone_name = _field(record, "time_zone", str)
    return Calendar(
        account=account, trading_mode=_field(record, "trading_mode", str), zone=_zone(zone_name) if zone_name else None, schedule=tuple(intervals),
        holidays=tuple(_holiday(item) for item in _field(record, "holidays", list)), updated_at=datetime.strptime(_field(record, "updated_at", str), _STAMP).replace(tzinfo=timezone.utc),
    )


# -- đóng hay mở ------------------------------------------------------------------------------------------------------------------------------


def _falls_on(holiday: Holiday, day: date) -> bool:
    return (day.month, day.day) == (holiday.day.month, holiday.day.day) if holiday.recurring else day == holiday.day


def _holiday_seconds(holiday: Holiday) -> tuple[int, int]:
    """Đoạn nghỉ trong ngày lễ, giây ``[đầu, cuối)``; không khai đủ hai mép thì trọn ngày."""
    if holiday.start_second is None or holiday.end_second is None:
        return 0, _DAY
    return holiday.start_second, holiday.end_second


def _in_holiday(holiday: Holiday, when: datetime) -> bool:
    local = when.astimezone(holiday.zone)
    if not _falls_on(holiday, local.date()):
        return False
    start, end = _holiday_seconds(holiday)
    return start <= local.hour * 3600 + local.minute * 60 + local.second < end


def closed_reason(calendar: Calendar, when: datetime) -> str | None:
    """None nếu symbol giao dịch được lúc ``when`` (UTC có múi giờ) theo lịch này, ngược lại lý do. Cùng luật với OE, kể cả: không khai múi giờ thì coi là mở."""
    if calendar.trading_mode != "ENABLED":
        return f"trading_mode={calendar.trading_mode}"
    if calendar.zone is None:
        return None
    local = when.astimezone(calendar.zone)
    second_of_week = ((local.weekday() + 1) % 7) * _DAY + local.hour * 3600 + local.minute * 60 + local.second
    if not any(start <= second_of_week < end for start, end in calendar.schedule):
        return "outside_hours"
    for holiday in calendar.holidays:
        if _in_holiday(holiday, when):
            return f"holiday:{holiday.name}"
    return None


def _wall_instants(day: date, second: int, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """Các lúc UTC ứng với giờ tường "``day`` 00:00 cộng ``second`` giây" ở ``zone`` (hai giá trị chỉ khác nhau quanh lúc đổi giờ)."""
    wall = datetime.combine(day, time(0)) + timedelta(seconds=second)
    return tuple(wall.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc) for fold in (0, 1))  # type: ignore[return-value]


def _change_points(calendar: Calendar, start: datetime, end: datetime) -> set[datetime]:
    """Mọi lúc trong ``(start, end)`` mà trạng thái đóng/mở CÓ THỂ đổi: mép các đoạn mở, mép các ngày lễ, và mỗi giờ tròn (lúc đổi giờ mùa hè/đông)."""
    points: set[datetime] = set()
    hour = start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while hour < end:
        points.add(hour)
        hour += timedelta(hours=1)
    if calendar.zone is None:
        return points
    first, last = start.astimezone(calendar.zone).date(), end.astimezone(calendar.zone).date()
    sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    for week in range(-1, (last - sunday).days // 7 + 2):
        anchor = sunday + timedelta(days=7 * week)
        for interval in calendar.schedule:
            for second in interval:
                points.update(_wall_instants(anchor, second, calendar.zone))
    for holiday in calendar.holidays:
        day = start.astimezone(holiday.zone).date() - timedelta(days=1)
        until = end.astimezone(holiday.zone).date() + timedelta(days=1)
        while day <= until:
            if _falls_on(holiday, day):
                for second in _holiday_seconds(holiday):
                    points.update(_wall_instants(day, second, holiday.zone))
            day += timedelta(days=1)
    return {point for point in points if start < point < end}


def _blocked_because(calendar: Calendar, when: datetime, rule: Rule) -> str | None:
    """None nếu thị trường mở liên tục trên cả ``[when - open_margin, when + close_margin)`` theo lịch này; ngược lại lý do: đang đóng, mới mở chưa đủ lâu, hay sắp đóng."""
    now_closed = closed_reason(calendar, when)
    if now_closed is not None:
        return f"closed({now_closed})"
    start, end = when - rule.open_margin, when + rule.close_margin
    for point in sorted(_change_points(calendar, start, end) | {start}):
        reason = closed_reason(calendar, point)
        if reason is not None:
            if point < when:
                return f"opened_under_{int(rule.open_margin.total_seconds())}s_ago({reason})"
            return f"closes_in_{int((point - when).total_seconds())}s({reason})"
    return None


# -- gộp các tài khoản --------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Calendars:
    """Lịch dùng được của một symbol (``usable``) và các tài khoản bị bỏ qua (``ignored``)."""

    usable: tuple[Calendar, ...]
    ignored: tuple[str, ...]

    def judge(self, when: datetime, rule: Rule) -> Verdict:
        """Kết luận cho lúc vào lệnh ``when`` (UTC có múi giờ): chặt nhất giữa các tài khoản; không có tài khoản nào dùng được thì UNKNOWN."""
        if not self.usable:
            return Verdict(UNKNOWN, (), 0, self.ignored)
        blocking = tuple(f"{calendar.account}:{reason}" for calendar in self.usable if (reason := _blocked_because(calendar, when, rule)) is not None)
        return Verdict(OUTSIDE if blocking else ALLOWED, blocking, len(self.usable), self.ignored)

    def all_closed(self, when: datetime) -> bool:
        """True khi có lịch dùng được và MỌI tài khoản đều đang đóng đúng lúc ``when`` (không tính biên)."""
        return bool(self.usable) and all(closed_reason(calendar, when) is not None for calendar in self.usable)


def read_calendars(records: Mapping[str, str], *, now: datetime, max_age: timedelta) -> Calendars:
    """Từ các bản ghi thô ({tài khoản: JSON}) của một symbol, giữ lại lịch dùng được: đọc được, symbol đang ENABLED, có múi giờ, và ghi chưa quá ``max_age`` trước ``now``."""
    usable: list[Calendar] = []
    ignored: list[str] = []
    for account in sorted(records):
        try:
            calendar = parse_calendar(account, records[account])
        except ValueError:
            ignored.append(f"{account}:bad_record")
            continue
        if calendar.trading_mode != "ENABLED":
            ignored.append(f"{account}:trading_mode={calendar.trading_mode}")
        elif calendar.zone is None:
            ignored.append(f"{account}:no_time_zone")
        elif now - calendar.updated_at > max_age:
            ignored.append(f"{account}:stale")
        else:
            usable.append(calendar)
    return Calendars(tuple(usable), tuple(ignored))
