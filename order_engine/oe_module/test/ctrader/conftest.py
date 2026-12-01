"""Phần riêng của nhánh ctrader trong cấu hình test (phần chung ở test/conftest.py)."""

import os

import pytest


@pytest.fixture
def env(monkeypatch):
    """Môi trường chung của test các file logic: sàn giả (FakeBroker), quy cách mã "#US30" (DE: US30), sổ vị thế sống, sổ lệnh Redis giả và danh sách các tin Discord đã "gửi" (`sent`)."""
    import tempfile
    import types
    from fake_platform import FakeBroker, converter_for, symbol_spec
    from engine.position_management import PositionBook
    from engine.record import discord
    from fake_redis import redis_backed_state_store
    sent = []
    monkeypatch.setattr(discord, "notify", lambda event, text: sent.append((event, text)))
    with tempfile.TemporaryDirectory() as tmp:
        state = redis_backed_state_store(os.path.join(tmp, "test.sqlite"))
        try:
            yield types.SimpleNamespace(broker=FakeBroker(), converter=converter_for(symbol_spec()), book=PositionBook(), state=state, sent=sent)
        finally:
            state.close()
