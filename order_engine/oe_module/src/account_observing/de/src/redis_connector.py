"""Rút gọn của `de/src/redis_connector.py` (DE): `make_client` và `read_config`, chép nguyên logic từ DE (2026-11-25). Cả hai chỉ TẠO kết nối / ĐỌC; không có lệnh ghi nào."""

from __future__ import annotations

import redis


def make_client(
    *, host: str, port: int, password: str, db: int, socket_timeout: float = 5.0, connect_timeout: float = 5.0, healthcheck_interval: int = 30
) -> redis.Redis:
    """Tạo kết nối tới một db của một Redis (chưa nối thật cho tới lệnh đầu tiên). Mật khẩu rỗng = không xác thực."""
    return redis.Redis(
        host=host,
        port=int(port),
        db=int(db),
        password=password or None,
        decode_responses=True,
        socket_timeout=float(socket_timeout),
        socket_connect_timeout=float(connect_timeout),
        health_check_interval=int(healthcheck_interval),
    )


def read_config(client: redis.Redis, *, key_prefix: str) -> tuple[int, str] | None:
    """Phiên bản MỚI NHẤT của config DE: ``(số phiên bản, văn bản)``, hoặc None nếu chưa có phiên bản nào. LIST ``{key_prefix}`` giữ số phiên bản (mới nhất đứng cuối), HASH ``{key_prefix}:{n}`` giữ field ``config``."""
    version = client.lindex(key_prefix, -1)
    if version is None:
        return None
    text = client.hget(f"{key_prefix}:{version}", "config")
    return None if text is None else (int(version), str(text))
