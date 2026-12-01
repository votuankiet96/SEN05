"""Phần riêng của nhánh metatrader trong cấu hình test (phần chung ở test/conftest.py).

Mọi test dùng client giả của pmt5api (fake_mtapi.FakeClient) sau Gateway THẬT, Redis giả, SQLite tạm; không kết nối thật nào, không đặt lệnh nào."""

import os

import pytest


@pytest.fixture(autouse=True)
def _metatrader_runtime_state(monkeypatch):
    """Phần riêng của MT5 trong việc cô lập trạng thái toàn cục: nhật ký giao dịch, tiền tệ Discord, và hộp thư thông báo hỏi lại broker ngay (không đợi nửa giây giữa hai lần hỏi).
    Nếu lõi chưa ghép được với nhánh này (không nạp được các module dưới) thì bỏ qua: test nào cần chúng sẽ tự báo lỗi nạp."""
    try:
        from engine.platform_interaction import event_transformation
        from engine.record import discord, journal
    except ImportError:
        yield
        return
    monkeypatch.setattr(event_transformation, "_POLL_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(discord, "_account_currency", "USD", raising=False)
    journal.close()
    yield
    journal.close()


@pytest.fixture
def env(monkeypatch):
    """Môi trường chung của test các file logic: sàn giả (client giả + Gateway thật), quy cách mã "US30.cash" (DE: US30), cấu hình thật, sổ vị thế sống, sổ lệnh Redis giả và danh sách
    các tin Discord đã "gửi" (`sent`)."""
    import tempfile
    import types
    from fake_platform import converter_for, make_client, make_config, make_gateway
    from engine.position_management import PositionBook
    from engine.record import discord
    from fake_redis import redis_backed_state_store
    sent = []
    monkeypatch.setattr(discord, "notify", lambda event, text: sent.append((event, text)))
    with tempfile.TemporaryDirectory() as tmp:
        client = make_client()
        gateway = make_gateway(client)
        state = redis_backed_state_store(os.path.join(tmp, "test.sqlite"))
        try:
            yield types.SimpleNamespace(
                client=client, gateway=gateway, converter=converter_for(gateway), book=PositionBook(), state=state, sent=sent, config=make_config(tmp),
            )
        finally:
            state.close()
            gateway.close()
