"""Discord: tin nghiệp vụ gửi 1 chiều qua Webhook vào 1 thread có sẵn (`?thread_id=` trên chính URL webhook).

`configure()` gọi 1 lần lúc khởi động; mọi module khác chỉ gọi `notify()`. Discord chỉ là kênh báo tin, không được ảnh hưởng luồng chính:
`notify()` chỉ bỏ tin vào hàng chờ rồi trả về ngay; một luồng gửi riêng gửi lần lượt đúng thứ tự, lỗi gửi chỉ ghi log. OE tự thoát -> chờ tối đa
_EXIT_WAIT_SECONDS cho tin còn trong hàng; tiến trình bị giết (dừng Scheduled Task, tắt máy) -> tin còn trong hàng mất.
"""

import atexit
import json
import logging
import queue
import re
import ssl
import threading
import urllib.request
from typing import Optional

import certifi

from engine.record.log import log_event, safe_error

_LOGGER = logging.getLogger(__name__)
# Bộ CA của certifi thay cho kho chứng chỉ Windows: kho của máy này thiếu CA ký chứng chỉ Discord (CERTIFICATE_VERIFY_FAILED, 29/09).
_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
# User-Agent riêng: Cloudflare đứng trước discord.com chặn User-Agent mặc định của urllib (403, mã 1010).
_USER_AGENT = "SEN05-OE-Discord-Notifier/1.0"

_DISCORD_EVENTS = {
    "SIZE_TOO_SMALL", "SIZE_CAPPED", "SIZE_UNRELIABLE",
    "ORDER_ACCEPTED", "ORDER_REJECTED", "ORDER_FILLED", "ORDER_DROPPED",
    "CLEANUP_FAILED", "POSITION_CLOSED", "SESSION_SUMMARY", "SESSION_SUMMARY_FAILED",
    "SIGNAL_SKIPPED", "STARTUP_UNRESOLVED", "STARTUP_RECOVERED", "STARTUP_COMPLETE", "CONNECTION_LOST",
    "SHUTDOWN", "UNEXPECTED_ERROR", "CLOSE_ALL_EXECUTED", "PLATFORM_WEDGED",
    "GROUP_PARTIAL", "GROUP_CLOSED", "CONFIGURATION_ERROR",
    "STATE_STORE_DOWN", "STATE_STORE_RECOVERED", "CONNECTION_RECOVERED",
}

_REASON_EN = {
    "reversed_or_manually_cancelled": "reversed by a new signal, or cancelled manually",
    "expired_good_till_date": "expired before it could fill",
}

# Lý do đóng vị thế (Deal.reason của platform_interaction) -> chữ cho người đọc. Lý do nền tảng không biết hoặc chưa phân biệt được ("sl_or_tp" của cTrader: nhật ký mới phân SL hay TP theo giá) không có chữ.
_CLOSE_REASON_EN = {"stop_loss": "stop loss", "take_profit": "take profit", "stop_out": "stop-out"}

_TRADE_SIDE_LABEL = {1: "BUY", 2: "SELL"}  # data_types.BUY=1, SELL=2 (hai nền tảng cùng số)

_MARKDOWN_SPECIAL = re.compile(r"([\\`*_~|>])")
_MAX_CONTENT_LENGTH = 2000
_QUEUE_LIMIT = 1000  # tin chờ gửi tối đa; log thật ~35 tin/ngày mỗi account (313 tin 26/10–04/11)
_EXIT_WAIT_SECONDS = 10.0

_webhook_url: Optional[str] = None
_thread_id: Optional[str] = None
_account_label: Optional[str] = None
_outbox: queue.Queue = queue.Queue(maxsize=_QUEUE_LIMIT)
_sender: Optional[threading.Thread] = None
_sender_lock = threading.Lock()


def configure(webhook_url: str, thread_id: str, account_label: Optional[str] = None) -> None:
    global _webhook_url, _thread_id, _account_label
    _webhook_url = webhook_url or None
    _thread_id = thread_id or None
    _account_label = account_label or None


def translate_reason(reason_code: str) -> str:
    return _REASON_EN.get(reason_code, reason_code)


def escape_markdown(text) -> str:
    return _MARKDOWN_SPECIAL.sub(r"\\\1", str(text))


def side_label(trade_side: int) -> str:
    return _TRADE_SIDE_LABEL.get(trade_side, str(trade_side))


def reason_suffix(close_reason) -> str:
    """" (stop loss)" ghép sau chữ "Position closed"; chuỗi rỗng khi chưa biết lý do rõ ràng."""
    text = _CLOSE_REASON_EN.get(close_reason)
    return f" ({text})" if text else ""


def size_label(lots: float) -> str:
    """Khối lượng cho người đọc, theo LOT (quy cách mã đã đổi từ đơn vị của nền tảng: SymbolSpec.lots)."""
    return f"{lots:.2f} lot"


def notify(event: str, text: str) -> None:
    """Bỏ tin vào hàng chờ rồi trả về ngay. Chỉ loại tin trong _DISCORD_EVENTS; quá 2000 ký tự (giới hạn của Discord) thì cắt.
    Hàng chờ đầy -> bỏ tin này, ghi log."""
    if not _webhook_url or not _thread_id:
        return
    if event.upper() not in _DISCORD_EVENTS:
        return
    if _account_label:
        text = f"`[{_account_label}]` {text}"
    if len(text) > _MAX_CONTENT_LENGTH:
        text = text[: _MAX_CONTENT_LENGTH - 3] + "..."
    request = urllib.request.Request(
        f"{_webhook_url}?thread_id={_thread_id}", data=json.dumps({"content": text}).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": _USER_AGENT},
    )
    _start_sender()
    try:
        _outbox.put_nowait((event, request))
    except queue.Full:
        log_event(_LOGGER, "ERROR", "DISCORD_QUEUE_FULL", "LOW", component="discord", source_event=event, limit=_outbox.maxsize)


def flush(timeout: float) -> bool:
    """Chờ tối đa `timeout` giây cho mọi tin trong hàng chờ gửi xong; True = đã xong."""
    with _outbox.all_tasks_done:
        return _outbox.all_tasks_done.wait_for(lambda: not _outbox.unfinished_tasks, timeout)


def _start_sender() -> None:
    global _sender
    with _sender_lock:
        if _sender is None:
            _sender = threading.Thread(target=_send_loop, name="discord-sender", daemon=True)
            _sender.start()


def _send_loop() -> None:
    while True:
        event, request = _outbox.get()
        try:
            urllib.request.urlopen(request, timeout=5, context=_SSL_CONTEXT)
            log_event(_LOGGER, "INFO", "DISCORD_MESSAGE_SENT", "NONE", component="discord", source_event=event)
        except Exception as exc:
            log_event(_LOGGER, "ERROR", "DISCORD_SEND_FAILED", "LOW", component="discord", source_event=event, error=safe_error(exc))
        finally:
            _outbox.task_done()


@atexit.register
def _flush_at_exit() -> None:
    """OE tự thoát (Ctrl+C, --check, --close-all, lỗi cấu hình, lỗi chưa bắt): chờ tối đa _EXIT_WAIT_SECONDS cho tin còn trong hàng."""
    if not flush(_EXIT_WAIT_SECONDS):
        log_event(_LOGGER, "WARNING", "DISCORD_UNSENT_AT_EXIT", "LOW", component="discord", unsent=_outbox.unfinished_tasks)
