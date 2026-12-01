"""Báo SỰ CỐ lên Discord mà KHÔNG bão tin.

Vấn đề: vòng reconnect của main.run chạy mỗi 5 giây; báo mỗi lần = hàng trăm tin/giờ khi Redis hay mạng hỏng lâu (mỗi tin lại là 1 request đồng bộ tới Discord, chờ tới 5 giây,
và có thể dính giới hạn 429 của Discord). Cách làm: 1 SỰ CỐ (cùng `key`) = tin ĐẦU báo ngay + tin NHẮC thưa (mỗi `repeat` phút nếu còn hỏng) + 1 tin KHI HẾT LỖI, sau khi hệ
thống đã chạy lại ổn định `stable` giây. Lỗi chập chờn (hết rồi lại hỏng trong lúc chờ ổn định) vẫn là CÙNG 1 sự cố — không sinh tin mới. Sự cố kéo dài 1 giờ ≈ 3 tin thay vì ≈ 720.

Tin "OE started" (STARTUP_COMPLETE) cũng không được lặp theo từng vòng chập chờn: khi đang có sự cố nó được GIỮ LẠI (up_notice) và đi kèm tin "hết lỗi", nên 1 lần đứt kết nối
ngắn vẫn chỉ là 2 tin (báo hỏng + báo hết lỗi kèm thông tin khởi động) như trước đây.

Trạng thái chỉ nằm trong RAM: restart OE là sự cố mới (tin "OE started" đã báo người vận hành rồi). File log vẫn ghi MỌI lần thử — chỉ Discord bị gom lại.
Thông số (`discord.alert_repeat_minutes`, `discord.alert_recovery_stable_seconds`) nằm ở oe_config.yaml: chỉnh xong chỉ cần restart.
"""

import time
from dataclasses import dataclass
from typing import Callable, Dict

from engine.record import discord

_repeat_seconds = 30 * 60.0
_stable_seconds = 120.0
_clock: Callable[[], float] = time.monotonic  # test thay bằng đồng hồ giả


@dataclass
class _Incident:
    opened_at: float
    last_failure_at: float
    last_notified_at: float
    failures: int  # tổng số lần lỗi của sự cố này
    skipped: int  # số lần lỗi KHÔNG báo kể từ tin gần nhất
    recovered_event: str
    recovered_headline: str


_incidents: Dict[str, _Incident] = {}
_held: Dict[str, str] = {}  # sự kiện -> nội dung MỚI NHẤT của tin "đã chạy" bị giữ lại trong lúc có sự cố (gửi kèm tin hết lỗi)


def configure(*, repeat_minutes: float, recovery_stable_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
    """Gọi 1 lần lúc khởi động (main.py), cùng chỗ với discord.configure. Xoá mọi sự cố đang mở."""
    global _repeat_seconds, _stable_seconds, _clock
    _repeat_seconds = float(repeat_minutes) * 60.0
    _stable_seconds = float(recovery_stable_seconds)
    _clock = clock
    _incidents.clear()
    _held.clear()


def _duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} s"
    minutes = seconds // 60
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"


def failure(key: str, event: str, headline: str, detail: str, *, recovered_event: str, recovered_headline: str) -> bool:
    """Ghi nhận 1 lần lỗi của sự cố `key`. Trả True nếu lần này CÓ gửi tin Discord (đầu tiên, hoặc nhắc thưa)."""
    now = _clock()
    incident = _incidents.get(key)
    if incident is None:
        _incidents[key] = _Incident(now, now, now, 1, 0, recovered_event, recovered_headline)
        discord.notify(event, f"🔴 **{headline}**\n{detail}")
        return True
    incident.last_failure_at = now
    incident.failures += 1
    if now - incident.last_notified_at >= _repeat_seconds:
        discord.notify(
            event,
            f"🔴 **{headline}** — still failing after {_duration(now - incident.opened_at)} "
            f"({incident.skipped} retries not reported)\n{detail}",
        )
        incident.last_notified_at = now
        incident.skipped = 0
        return True
    incident.skipped += 1
    return False


def up_notice(event: str, text: str) -> bool:
    """Tin "hệ thống đã chạy" (vd OE started). Không có sự cố nào đang mở -> gửi ngay (True). Đang có sự cố -> GIỮ lại, gửi kèm tin hết lỗi (tick), tin mới đè tin cũ cùng `event`."""
    if not _incidents:
        discord.notify(event, text)
        return True
    _held[event] = text
    return False


def tick() -> None:
    """Gọi MỖI vòng lặp chính khi mọi thứ đang chạy (rẻ: không có sự cố mở thì thoát ngay). Sự cố nào đã ổn định đủ `stable` giây thì báo "hết lỗi" 1 lần và đóng.
    Sự cố cuối cùng đóng thì tin hết lỗi mang theo các tin "đã chạy" đang giữ."""
    if not _incidents:
        return
    now = _clock()
    for key, incident in list(_incidents.items()):
        if now - incident.last_failure_at < _stable_seconds:
            continue
        del _incidents[key]
        attempts = "1 failed attempt" if incident.failures == 1 else (
            f"{incident.failures} failed attempts over {_duration(incident.last_failure_at - incident.opened_at)}")
        text = f"🟢 **{incident.recovered_headline}** — {attempts}"
        if not _incidents and _held:
            text += "\n" + "\n".join(_held.values())
            _held.clear()
        discord.notify(incident.recovered_event, text)
