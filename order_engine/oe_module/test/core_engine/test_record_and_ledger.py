"""Test thuần của nhóm ghi chép (log, Discord): KHÔNG cần cTrader hay Redis, không đụng nhóm logic.
Phần cTrader có test riêng ở test_platform_*.py; các chặng logic ở test_<tên file>.py."""

import json
import logging
import os
import oe_paths
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
from engine.platform_interaction.data_types import BUY, SELL  # noqa: E402  (cả hai nhánh nền tảng đều có)

from engine.record.log import log_event, safe_error  # noqa: E402


def test_log_event_formats_structured_key_value_line(caplog):
    # Dinh dang moi (hoc theo dp_program/log.py): component=x event=Y risk=Z pid=N field=value...
    # Cung kiem tra chuan hoa: event/risk truyen thuong -> UPPER, component truyen hoa -> lower.
    test_logger = logging.getLogger("test.log_event")
    with caplog.at_level(logging.INFO, logger="test.log_event"):
        log_event(test_logger, "INFO", "order_accepted", "none", component="ORDERS",
                   client_order_id="x", order_id=999, price=51772.0)
    assert "event=ORDER_ACCEPTED" in caplog.text
    assert "risk=NONE" in caplog.text
    assert "component=orders" in caplog.text
    assert "client_order_id=x" in caplog.text
    assert "order_id=999" in caplog.text


def test_log_event_rejects_invalid_field_name():
    # Bat loi ngay luc goi thay vi sinh ra 1 dong log khong parse duoc.
    with pytest.raises(ValueError):
        log_event(logging.getLogger("test.log_event"), "INFO", "X", "NONE", component="c", **{"Bad-Field": 1})


def test_log_event_rejects_unknown_risk():
    with pytest.raises(ValueError):
        log_event(logging.getLogger("test.log_event"), "INFO", "X", "SEVERE", component="c")


def test_log_event_rejects_an_invalid_event_name():
    with pytest.raises(ValueError, match="invalid log event"):
        log_event(logging.getLogger("test.log_event"), "INFO", "bad event", "NONE", component="c")


def test_log_event_hides_fields_named_like_secrets_and_webhook_tokens_in_free_text(caplog):
    logger = logging.getLogger("test.log_secret")
    with caplog.at_level(logging.INFO, logger="test.log_secret"):
        log_event(logger, "INFO", "SECRET_CHECK", "NONE", component="test", password="hunter2", webhook_url="https://discord.com/api/webhooks/123/abc",
                  note="POST https://discord.com/api/webhooks/123/SECRETTOKEN failed")
    assert "password=[REDACTED]" in caplog.text and "hunter2" not in caplog.text
    assert "webhook_url=[REDACTED]" in caplog.text
    assert "webhooks/123/[REDACTED]" in caplog.text and "SECRETTOKEN" not in caplog.text  # id còn để đối chiếu, token bị che


def test_safe_error_cuts_a_long_message_to_its_limit():
    text = safe_error(RuntimeError("x" * 1000), limit=50)
    assert len(text) == 50 and text.endswith("...")


def test_configure_logging_writes_utc_lines_to_one_rotating_file_per_account(tmp_path, monkeypatch):
    import re
    from logging.handlers import RotatingFileHandler
    from engine.record import log
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    monkeypatch.setattr(root, "_oe_configured", False, raising=False)
    try:
        log.configure_logging(str(tmp_path / "logs" / "mc1"))
        handler = next(h for h in root.handlers if isinstance(h, RotatingFileHandler))
        assert handler.baseFilename == os.path.abspath(str(tmp_path / "logs" / "mc1" / "oe.log"))
        assert (handler.maxBytes, handler.backupCount) == (10_000_000, 5)  # 6 file x 10 MB mỗi account rồi xoá file cũ nhất
        log_event(logging.getLogger("test.configure"), "INFO", "CONFIG_CHECK", "NONE", component="test")
        handler.flush()
        line = open(handler.baseFilename, encoding="utf-8").read().strip().splitlines()[-1]
        assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ INFO component=test event=CONFIG_CHECK risk=NONE pid=\d+$", line)
    finally:
        for handler in root.handlers:
            if handler not in saved_handlers:
                handler.close()
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


def test_discord_messages_carry_the_account_label(monkeypatch):
    from engine.record import discord
    posted = []
    monkeypatch.setattr(discord.urllib.request, "urlopen", lambda request, timeout=5, context=None: posted.append(json.loads(request.data)["content"]))
    discord.configure("https://discord.test/api/webhooks/1/abc", "999", account_label="mc1")
    try:
        discord.notify("ORDER_FILLED", "filled")
        assert discord.flush(5)
    finally:
        discord.configure("", "")
    assert posted == ["`[mc1]` filled"]  # nhầm thread giữa 2 account vẫn nhận ra tin của ai


def test_a_failed_discord_send_is_only_logged_and_never_reaches_the_trading_flow(monkeypatch, caplog):
    from engine.record import discord

    def _down(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(discord.urllib.request, "urlopen", _down)
    discord.configure("https://discord.test/api/webhooks/1/abc", "999")
    try:
        with caplog.at_level(logging.ERROR):
            discord.notify("ORDER_FILLED", "filled")  # không được ném lỗi ra nơi gọi
            assert discord.flush(5)
    finally:
        discord.configure("", "")
    assert "event=DISCORD_SEND_FAILED" in caplog.text and "network down" in caplog.text


def test_discord_notify_skips_internal_reasoning_events(monkeypatch):
    # 2026-09-27: PLAN_COMPUTED/FX_CONVERSION_APPLIED/EXPOSURE_DECISION bi bo khoi push (nguon nhieu
    # chinh - fire tren MOI tin hieu ke ca khong co gi xay ra). Van con day du trong file log, chi
    # khong duoc goi sang webhook nua. 2026-09-29: chuyen tu Telegram sang Discord, hanh vi loc giu
    # nguyen - chi doi kenh gui.
    from engine.record import discord

    calls = []
    monkeypatch.setattr(discord.urllib.request, "urlopen", lambda *a, **k: calls.append(1))
    discord.configure("https://discord.test/webhook", "fake-thread-id")
    try:
        discord.notify("PLAN_COMPUTED", "x")
        discord.notify("FX_CONVERSION_APPLIED", "x")
        discord.notify("EXPOSURE_DECISION", "x")
        assert discord.flush(5) and calls == []
        discord.notify("ORDER_FILLED", "x")
        assert discord.flush(5) and calls == [1]
    finally:
        discord.configure("", "")


def test_discord_notify_posts_json_content_to_thread_url(monkeypatch):
    # Discord Execute Webhook: dinh den 1 thread co san bang query param ?thread_id= tren chinh URL
    # webhook (help.developers.discord.com/resources/webhook - "Send a message to the specified
    # thread within a webhook's channel"); noi dung nam o field JSON "content", khong co khai niem
    # parse_mode nhu Telegram - markdown duoc hieu thang trong content.
    from engine.record import discord

    captured = {}

    def _fake_urlopen(request, timeout=5, context=None):
        captured["url"] = request.full_url
        captured["data"] = request.data
        captured["content_type"] = request.get_header("Content-type")
        class _Resp:
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        return _Resp()

    monkeypatch.setattr(discord.urllib.request, "urlopen", _fake_urlopen)
    discord.configure("https://discord.test/api/webhooks/1/abc", "999")
    try:
        discord.notify("ORDER_FILLED", "**hello**")
        assert discord.flush(5)
        assert captured["url"] == "https://discord.test/api/webhooks/1/abc?thread_id=999"
        assert captured["content_type"] == "application/json"
        assert json.loads(captured["data"]) == {"content": "**hello**"}
    finally:
        discord.configure("", "")


def test_discord_notify_truncates_content_over_discord_limit(monkeypatch):
    # Gioi han cung cua Discord: "up to 2000 characters" - vuot qua se bi server tu choi ca tin nhan
    # thay vi cat bot; tu cat truoc de khong bao gio mat han 1 thong bao vi qua dai.
    from engine.record import discord

    captured = {}
    monkeypatch.setattr(discord.urllib.request, "urlopen",
                        lambda request, timeout=5, context=None: captured.update(data=request.data))
    discord.configure("https://discord.test/webhook", "999")
    try:
        discord.notify("ORDER_FILLED", "x" * 2500)
        assert discord.flush(5)
        sent = json.loads(captured["data"])["content"]
        assert len(sent) == 2000
        assert sent.endswith("...")
    finally:
        discord.configure("", "")


def test_notify_hands_the_message_over_at_once_and_the_sender_keeps_the_order(monkeypatch):
    # Discord chỉ là kênh báo tin: luồng chính không chờ mạng; luồng gửi riêng gửi lần lượt, đúng thứ tự.
    from engine.record import discord
    posted = []

    def slow(request, timeout=5, context=None):
        time.sleep(0.3)
        posted.append(json.loads(request.data)["content"])

    monkeypatch.setattr(discord.urllib.request, "urlopen", slow)
    discord.configure("https://discord.test/api/webhooks/1/abc", "999")
    try:
        started = time.monotonic()
        for text in ("1", "2", "3"):
            discord.notify("ORDER_FILLED", text)
        handed_over = time.monotonic() - started
        assert discord.flush(10)
    finally:
        discord.configure("", "")
    assert handed_over < 0.2  # gửi ngay trong luồng chính sẽ mất ít nhất 3 × 0.3 giây
    assert posted == ["1", "2", "3"]


def test_the_outbox_limits_are_the_agreed_defaults():
    from engine.record import discord
    assert (discord._QUEUE_LIMIT, discord._outbox.maxsize, discord._EXIT_WAIT_SECONDS) == (1000, 1000, 10.0)


def test_a_full_outbox_drops_the_new_message_and_says_so_in_the_log(monkeypatch, caplog):
    from engine.record import discord
    started, release, posted = threading.Event(), threading.Event(), []

    def stuck(request, timeout=5, context=None):
        started.set()
        release.wait(5)
        posted.append(json.loads(request.data)["content"])

    monkeypatch.setattr(discord.urllib.request, "urlopen", stuck)
    monkeypatch.setattr(discord._outbox, "maxsize", 1)
    discord.configure("https://discord.test/api/webhooks/1/abc", "999")
    try:
        with caplog.at_level(logging.ERROR):
            discord.notify("ORDER_FILLED", "a")
            assert started.wait(5)  # "a" đang gửi, hàng chờ trống
            discord.notify("ORDER_FILLED", "b")  # nằm chờ: hàng đầy (1/1)
            discord.notify("ORDER_FILLED", "c")  # bỏ, ghi log
            assert discord.flush(0.1) is False  # "a" chưa gửi xong: chờ có giới hạn, không treo
            release.set()
            assert discord.flush(5)
    finally:
        release.set()
        discord.configure("", "")
    assert posted == ["a", "b"]
    assert "event=DISCORD_QUEUE_FULL" in caplog.text and "source_event=ORDER_FILLED" in caplog.text


_EXIT_CHILD = (
    "import sys, time, urllib.request\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from engine.record import discord\n"
    "out = open(sys.argv[2], 'a', encoding='utf-8')\n"
    "def slow(request, timeout=5, context=None):\n"
    "    time.sleep(float(sys.argv[3]))\n"
    "    out.write(request.data.decode() + '\\n')\n"
    "    out.flush()\n"
    "urllib.request.urlopen = slow\n"
    "discord._EXIT_WAIT_SECONDS = float(sys.argv[4])\n"
    "discord.configure('https://discord.test/api/webhooks/1/abc', '999')\n"
    "for text in ('a', 'b', 'c'):\n"
    "    discord.notify('ORDER_FILLED', text)\n"
)


@pytest.mark.parametrize("send_seconds, exit_wait, expected, warned", [
    (0.1, 10.0, ['{"content": "a"}', '{"content": "b"}', '{"content": "c"}'], False),  # đủ giờ: gửi nốt cả 3, đúng thứ tự
    (2.0, 0.3, [], True),  # Discord quá chậm: không giữ OE lại quá giới hạn, log số tin chưa gửi
], ids=["sent_before_exit", "exit_not_held"])
def test_messages_still_waiting_go_out_before_oe_exits_within_the_time_limit(tmp_path, send_seconds, exit_wait, expected, warned):
    out = tmp_path / "sent.txt"
    out.write_text("", encoding="utf-8")
    result = subprocess.run([sys.executable, "-B", "-c", _EXIT_CHILD, _SRC_DIR, str(out), str(send_seconds), str(exit_wait)],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert out.read_text(encoding="utf-8").splitlines() == expected
    assert ("event=DISCORD_UNSENT_AT_EXIT" in result.stderr and "unsent=3" in result.stderr) is warned


def test_translate_reason_known_and_unknown_codes():
    from engine.record import discord
    assert discord.translate_reason("expired_good_till_date") == "expired before it could fill"
    assert discord.translate_reason("some_future_reason") == "some_future_reason"  # khong co -> giu nguyen


def test_size_label_shows_the_lots_the_symbol_spec_computed():
    from engine.record import discord
    assert discord.size_label(1.05) == "1.05 lot" and discord.size_label(0.5) == "0.50 lot"  # đổi từ khối lượng của nền tảng ra lot là việc của quy cách mã (SymbolSpec.lots)


def test_reason_suffix_only_names_a_reason_the_platform_is_sure_about():
    from engine.record import discord
    assert discord.reason_suffix("stop_loss") == " (stop loss)" and discord.reason_suffix("take_profit") == " (take profit)" and discord.reason_suffix("stop_out") == " (stop-out)"
    assert discord.reason_suffix("sl_or_tp") == "" and discord.reason_suffix(None) == ""  # chưa phân biệt được / chưa biết: giữ tin như cũ


def test_side_label_buy_and_sell():
    from engine.record import discord
    assert discord.side_label(BUY) == "BUY"
    assert discord.side_label(SELL) == "SELL"


def test_escape_markdown_escapes_special_characters():
    from engine.record import discord
    assert discord.escape_markdown("a *b* _c_ `d` ~e~ f|g >h \\i") == r"a \*b\* \_c\_ \`d\` \~e\~ f\|g \>h \\i"


def test_safe_error_redacts_secret_value():
    # Quan trong: config.yaml gio chua secret plaintext, va URL refresh token nhet client_secret
    # thang vao query string - loi mang lo URL do vao exception message phai duoc che truoc khi log.
    exc = RuntimeError("failed calling https://x?client_secret=abc123XYZ&foo=bar")
    text = safe_error(exc)
    assert "abc123XYZ" not in text
    assert "client_secret=[REDACTED]" in text
