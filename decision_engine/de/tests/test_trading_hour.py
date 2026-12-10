"""Test trading_hour.py (quy chuẩn giờ giao dịch) — thuần, không Redis.

Luật đóng/mở phải TRÙNG luật OE đang dùng để bỏ tín hiệu: ``_oe_unavailable`` và ``_oe_within_holiday`` dưới đây là bản chép luật của ctrader transaction_spec (đọc trên máy OE 03/12/2026), dùng làm MÔ HÌNH ĐỐI CHIẾU.
Mọi lịch ở đây là lịch GIẢ để kiểm luật, không phải lịch thật của sàn nào.
"""

from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from de.src.trading_hour import (
    ALLOWED,
    OUTSIDE,
    UNKNOWN,
    Rule,
    closed_reason,
    parse_calendar,
    read_calendars,
)

UTC = timezone.utc
DAY = 86400
RULE = Rule(open_margin=timedelta(hours=1), close_margin=timedelta(hours=1), max_age=timedelta(days=7), enforce=False)
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


def _days(day: date) -> int:
    return (day - date(1970, 1, 1)).days


def _holiday(day: date, *, zone: str = "UTC", start: int | None = None, end: int | None = None, recurring: bool = False, name: str = "Le thu") -> dict:
    return {"name": name, "time_zone": zone, "date_days": _days(day), "recurring": recurring, "start_second": start, "end_second": end}


def _record(schedule: list, *, zone: str = "UTC", holidays: list | None = None, mode: str = "ENABLED", updated: datetime = NOW) -> dict:
    return {"schema": 1, "broker_symbol": "X", "trading_mode": mode, "time_zone": zone, "schedule": schedule, "holidays": holidays or [], "updated_at": updated.strftime("%Y-%m-%d %H:%M:%S")}


def _nightly_break(start_hour: int = 22, end_hour: int = 23) -> list:
    """Chủ nhật mở từ ``end_hour``; thứ Hai-thứ Năm nghỉ mỗi tối ``[start_hour, end_hour)``; thứ Sáu đóng lúc ``start_hour``."""
    schedule = [[end_hour * 3600, DAY]]
    for day in range(1, 5):
        schedule += [[day * DAY, day * DAY + start_hour * 3600], [day * DAY + end_hour * 3600, (day + 1) * DAY]]
    return [*schedule, [5 * DAY, 5 * DAY + start_hour * 3600]]


def _calendar(record: dict, account: str = "MC1"):
    return parse_calendar(account, json.dumps(record))


def _books(*records: dict, now: datetime = NOW):
    return read_calendars({f"MC{index + 1}": json.dumps(record) for index, record in enumerate(records)}, now=now, max_age=RULE.max_age)


# -- mô hình đối chiếu: luật của OE ------------------------------------------------------------------------------------------------------------


def _oe_within_holiday(holiday: dict, now_utc: datetime) -> bool:
    local = now_utc.astimezone(ZoneInfo(holiday["time_zone"]))
    holiday_date = date(1970, 1, 1) + timedelta(days=holiday["date_days"])
    if holiday["recurring"]:
        same_day = (local.month, local.day) == (holiday_date.month, holiday_date.day)
    else:
        same_day = local.date() == holiday_date
    if not same_day:
        return False
    if holiday["start_second"] is None or holiday["end_second"] is None:
        return True
    second_of_day = local.hour * 3600 + local.minute * 60 + local.second
    return holiday["start_second"] <= second_of_day < holiday["end_second"]


def _oe_unavailable(record: dict, now_utc: datetime) -> str | None:
    if record["trading_mode"] != "ENABLED":
        return f"trading_mode={record['trading_mode']}"
    if not record["time_zone"]:
        return None
    local = now_utc.astimezone(ZoneInfo(record["time_zone"]))
    second_of_week = ((local.weekday() + 1) % 7) * 86400 + local.hour * 3600 + local.minute * 60 + local.second
    if not any(start <= second_of_week < end for start, end in record["schedule"]):
        return "outside_symbol_trading_hours"
    for holiday in record["holidays"]:
        if _oe_within_holiday(holiday, now_utc):
            return f"holiday_{holiday['name']}"
    return None


def _oracle_records() -> list[dict]:
    """Vài lịch khác hẳn nhau, quanh hai lần đổi giờ mùa đông 2026 (châu Âu 25/10, Mỹ 01/11) và lễ Tạ ơn."""
    new_york = [[day * DAY + 9 * 3600 + 1800, day * DAY + 16 * 3600] for day in range(1, 6)]
    athens = [[3600, DAY]] + [[day * DAY, (day + 1) * DAY] for day in range(1, 5)] + [[5 * DAY, 5 * DAY + 23 * 3600]]
    return [
        _record(_nightly_break()),
        _record(new_york, zone="America/New_York", holidays=[_holiday(date(2026, 11, 26), zone="America/New_York"), _holiday(date(2026, 11, 27), zone="America/New_York", start=13 * 3600, end=DAY)]),
        _record(athens, zone="Europe/Athens", holidays=[_holiday(date(2000, 10, 28), zone="Europe/Athens", recurring=True, start=12 * 3600, end=15 * 3600), _holiday(date(2026, 10, 21), start=0, end=7 * 3600)]),
        _record([[0, 7 * DAY]], holidays=[_holiday(date(2026, 10, 31), start=3 * 3600, end=4 * 3600 + 1800)]),
    ]


def _open_throughout(record: dict, start: datetime, end: datetime) -> bool:
    """Mọi lúc trong ``[start, end)`` đều mở theo luật OE; các lịch thử chỉ đổi trạng thái đúng phút tròn nên chỉ cần xét ``start`` và mọi phút tròn sau nó."""
    moment = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
    points = [start]
    while moment < end:
        points.append(moment)
        moment += timedelta(minutes=1)
    return all(_oe_unavailable(record, point) is None for point in points)


def test_dong_hay_mo_trung_luat_cua_oe_o_moi_7_phut_trong_sau_tuan() -> None:
    for record in _oracle_records():
        calendar, moment, end = _calendar(record), _at("2026-10-18 00:00:00"), _at("2026-11-30 00:00:00")
        while moment < end:
            expected, found = _oe_unavailable(record, moment), closed_reason(calendar, moment)
            assert (expected is None) == (found is None), (record["time_zone"], moment, expected, found)
            if expected is not None:
                assert expected.startswith("holiday_") == found.startswith("holiday:"), (moment, expected, found)
            moment += timedelta(minutes=7)


def test_phan_quyet_co_bien_trung_voi_xet_tung_phut_theo_luat_oe() -> None:
    chooser = random.Random(312)
    records = _oracle_records()
    first, span = _at("2026-10-19 00:00:00"), int((_at("2026-11-29 00:00:00") - _at("2026-10-19 00:00:00")).total_seconds())
    seen = {ALLOWED: 0, OUTSIDE: 0}
    for index in range(1600):
        record = records[index % len(records)]
        moment = first + timedelta(seconds=chooser.randrange(span))
        if index % 2:  # nửa số mẫu ép vào quanh phút tròn để đụng đúng các mép
            moment = moment.replace(second=0) + timedelta(seconds=chooser.choice((-1, 0, 1)))
        expected = ALLOWED if _oe_unavailable(record, moment) is None and _open_throughout(record, moment - RULE.open_margin, moment + RULE.close_margin) else OUTSIDE
        verdict = _books(record).judge(moment, RULE)
        assert verdict.state == expected, (record["time_zone"], moment, verdict)
        seen[expected] += 1
    assert min(seen.values()) > 100  # mẫu phủ cả hai phía


# -- biên và các ca điển hình -------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "state", "reason"),
    [
        ("2026-11-24 21:00:00", ALLOWED, None),  # đúng 1 giờ trước giờ nghỉ 22:00
        ("2026-11-24 21:00:01", OUTSIDE, "closes_in_3599s"),
        ("2026-11-24 21:59:59", OUTSIDE, "closes_in_1s"),
        ("2026-11-24 22:00:00", OUTSIDE, "closed(outside_hours)"),
        ("2026-11-24 23:00:00", OUTSIDE, "opened_under_3600s_ago"),
        ("2026-11-24 23:59:59", OUTSIDE, "opened_under_3600s_ago"),
        ("2026-11-25 00:00:00", ALLOWED, None),  # đúng 1 giờ sau khi mở lại; đoạn trước và sau nửa đêm là MỘT đoạn mở
        ("2026-11-27 21:00:00", ALLOWED, None),  # thứ Sáu: đúng 1 giờ trước đóng cuối tuần
        ("2026-11-27 21:30:00", OUTSIDE, "closes_in_1800s"),
        ("2026-11-28 12:00:00", OUTSIDE, "closed(outside_hours)"),
        ("2026-11-29 23:30:00", OUTSIDE, "opened_under_3600s_ago"),  # Chủ nhật vừa mở
        ("2026-11-30 00:00:00", ALLOWED, None),
    ],
)
def test_nghi_giua_ngay_va_cuoi_tuan_chan_dung_mot_gio_moi_ben(moment: str, state: str, reason: str | None) -> None:
    verdict = _books(_record(_nightly_break())).judge(_at(moment), RULE)
    assert verdict.state == state and verdict.judged == 1
    assert (verdict.blocking == ()) == (reason is None)
    if reason is not None:
        assert verdict.blocking[0].startswith(f"MC1:{reason}"), verdict.blocking


def test_symbol_chay_ca_tuan_khong_bao_gio_bi_chan_ke_ca_qua_ranh_tuan() -> None:
    for schedule in ([[0, 7 * DAY]], [[3 * DAY, 7 * DAY], [0, 3 * DAY]]):
        book = _books(_record(schedule))
        for moment in ("2026-11-28 23:59:59", "2026-11-29 00:00:00", "2026-11-29 00:30:00", "2026-12-02 00:00:00"):
            assert book.judge(_at(moment), RULE).state == ALLOWED, (schedule, moment)


def test_le_dong_som_va_le_tron_ngay_cung_tinh_bien() -> None:
    early = _books(_record([[0, 7 * DAY]], holidays=[_holiday(date(2026, 11, 26), start=19 * 3600, end=DAY, name="Early Close")]))
    assert early.judge(_at("2026-11-26 18:00:00"), RULE).state == ALLOWED
    late = early.judge(_at("2026-11-26 18:00:01"), RULE)
    assert late.state == OUTSIDE and late.blocking == ("MC1:closes_in_3599s(holiday:Early Close)",)
    assert early.judge(_at("2026-11-27 00:59:59"), RULE).state == OUTSIDE and early.judge(_at("2026-11-27 01:00:00"), RULE).state == ALLOWED
    whole = _books(_record([[0, 7 * DAY]], holidays=[_holiday(date(2026, 11, 26))]))
    assert whole.judge(_at("2026-11-25 23:00:00"), RULE).state == ALLOWED and whole.judge(_at("2026-11-26 12:00:00"), RULE).state == OUTSIDE
    assert whole.judge(_at("2026-11-27 00:30:00"), RULE).state == OUTSIDE and whole.judge(_at("2026-11-27 01:00:00"), RULE).state == ALLOWED


def test_doan_nghi_ngan_va_mep_lech_gio_tron_van_bi_bat() -> None:
    closing_half_past = _books(_record([[0, DAY + 22 * 3600 + 1800]]))  # thứ Hai đóng 22:30
    verdict = closing_half_past.judge(_at("2026-11-23 21:45:00"), RULE)
    assert verdict.state == OUTSIDE and verdict.blocking == ("MC1:closes_in_2700s(outside_hours)",)
    short_break = _books(_record([[0, DAY + 10 * 3600 + 900], [DAY + 10 * 3600 + 2700, 7 * DAY]]))  # nghỉ 10:15-10:45, nằm giữa hai giờ tròn
    assert short_break.judge(_at("2026-11-23 09:30:00"), RULE).state == OUTSIDE and short_break.judge(_at("2026-11-23 11:40:00"), RULE).state == OUTSIDE
    assert short_break.judge(_at("2026-11-23 11:45:00"), RULE).state == ALLOWED
    maintenance = _books(_record([[0, 7 * DAY]], holidays=[_holiday(date(2026, 11, 23), start=22 * 3600 + 900, end=22 * 3600 + 2700, name="Bao tri")]))
    assert maintenance.judge(_at("2026-11-23 21:30:00"), RULE).blocking == ("MC1:closes_in_2700s(holiday:Bao tri)",)


def test_mep_doan_nghi_le_gom_dau_va_bo_cuoi() -> None:
    calendar = _calendar(_record([[0, 7 * DAY]], holidays=[_holiday(date(2026, 11, 23), start=3 * 3600, end=4 * 3600)]))
    assert closed_reason(calendar, _at("2026-11-23 02:59:59")) is None and closed_reason(calendar, _at("2026-11-23 03:00:00")) == "holiday:Le thu"
    assert closed_reason(calendar, _at("2026-11-23 03:59:59")) == "holiday:Le thu" and closed_reason(calendar, _at("2026-11-23 04:00:00")) is None


def test_lich_theo_gio_dia_phuong_tu_doi_theo_gio_mua_dong() -> None:
    book = _books(_record([[day * DAY + 9 * 3600 + 1800, day * DAY + 16 * 3600] for day in range(1, 6)], zone="America/New_York"))
    assert book.judge(_at("2026-10-30 14:30:00"), RULE).state == ALLOWED and book.judge(_at("2026-10-30 14:29:59"), RULE).state == OUTSIDE  # EDT: mở 13:30 UTC
    assert book.judge(_at("2026-11-02 15:30:00"), RULE).state == ALLOWED and book.judge(_at("2026-11-02 15:29:59"), RULE).state == OUTSIDE  # EST: mở 14:30 UTC


def test_bien_bang_khong_chi_hoi_dang_mo_hay_dong() -> None:
    none = Rule(timedelta(0), timedelta(0), RULE.max_age, False)
    book = _books(_record(_nightly_break()))
    assert book.judge(_at("2026-11-24 21:59:59"), none).state == ALLOWED and book.judge(_at("2026-11-24 22:00:00"), none).state == OUTSIDE


# -- nhiều tài khoản, lịch không dùng được -------------------------------------------------------------------------------------------------------


def test_nhieu_tai_khoan_lay_lich_chat_nhat_va_neu_tai_khoan_chan() -> None:
    open_all, nightly = _record([[0, 7 * DAY]]), _record(_nightly_break())
    verdict = _books(open_all, nightly).judge(_at("2026-11-24 21:30:00"), RULE)
    assert verdict.state == OUTSIDE and verdict.judged == 2 and [entry.split(":")[0] for entry in verdict.blocking] == ["MC2"]
    assert _books(open_all, nightly).judge(_at("2026-11-24 12:00:00"), RULE).state == ALLOWED


def test_tai_khoan_khong_dung_duoc_lich_bi_bo_qua_va_khong_con_ai_thi_khong_biet() -> None:
    good = json.dumps(_record(_nightly_break()))
    records = {
        "A": "khong phai json", "B": json.dumps(_record([[0, 7 * DAY]], mode="CLOSE_ONLY_MODE")), "C": json.dumps(_record([], zone="")),
        "D": json.dumps(_record([[0, 7 * DAY]], updated=NOW - timedelta(days=7, seconds=1))), "E": good,
    }
    book = read_calendars(records, now=NOW, max_age=RULE.max_age)
    assert [calendar.account for calendar in book.usable] == ["E"]
    assert book.ignored == ("A:bad_record", "B:trading_mode=CLOSE_ONLY_MODE", "C:no_time_zone", "D:stale")
    del records["E"]
    verdict = read_calendars(records, now=NOW, max_age=RULE.max_age).judge(_at("2026-11-24 12:00:00"), RULE)
    assert verdict.state == UNKNOWN and verdict.judged == 0 and len(verdict.ignored) == 4
    empty = read_calendars({}, now=NOW, max_age=RULE.max_age)
    assert empty.judge(NOW, RULE).state == UNKNOWN and not empty.all_closed(NOW)
    fresh = read_calendars({"D": json.dumps(_record([[0, 7 * DAY]], updated=NOW - timedelta(days=7)))}, now=NOW, max_age=RULE.max_age)
    assert len(fresh.usable) == 1  # đúng bằng tuổi tối đa vẫn dùng được


def test_all_closed_chi_dung_khi_moi_tai_khoan_deu_dong_dung_luc_do() -> None:
    book = _books(_record(_nightly_break()), _record(_nightly_break(21, 22)))
    assert book.all_closed(_at("2026-11-28 12:00:00"))
    assert not book.all_closed(_at("2026-11-24 22:30:00"))  # MC2 đã mở lại lúc 22:00
    assert not book.all_closed(_at("2026-11-24 12:00:00"))


@pytest.mark.parametrize(
    "change",
    [
        {"schema": 2}, {"schedule": None}, {"schedule": [[10, 10]]}, {"schedule": [[-1, 5]]}, {"schedule": [[0, True]]}, {"schedule": [[0, 5, 9]]}, {"time_zone": "Sao/Hoa"},
        {"time_zone": 7}, {"trading_mode": None}, {"holidays": "khong"}, {"holidays": [7]}, {"holidays": [{"name": "x", "time_zone": "", "date_days": 1, "recurring": False}]},
        {"holidays": [{"name": "x", "time_zone": "UTC", "date_days": "1", "recurring": False}]}, {"holidays": [{"name": "x", "time_zone": "UTC", "date_days": 1, "recurring": 0}]},
        {"holidays": [{"name": "x", "time_zone": "UTC", "date_days": 1, "recurring": False, "start_second": "0"}]}, {"updated_at": "hom qua"}, {"updated_at": None},
    ],
)
def test_ban_ghi_sai_khuon_bi_tu_choi(change: dict) -> None:
    with pytest.raises(ValueError):
        parse_calendar("MC1", json.dumps({**_record([[0, 7 * DAY]]), **change}))


def test_ban_ghi_dung_khuon_doc_du_cac_truong() -> None:
    calendar = _calendar(_record(_nightly_break(), zone="Europe/Athens", holidays=[_holiday(date(2026, 11, 26), start=0, end=60)]), "MC3-CT-FT-1")
    assert calendar.account == "MC3-CT-FT-1" and calendar.trading_mode == "ENABLED" and calendar.zone == ZoneInfo("Europe/Athens") and len(calendar.schedule) == 10
    assert calendar.holidays[0].day == date(2026, 11, 26) and (calendar.holidays[0].start_second, calendar.holidays[0].end_second) == (0, 60) and calendar.updated_at == NOW
