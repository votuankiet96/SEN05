"""Cho phép `import de.src.*` khi chạy pytest từ bất kỳ thư mục nào.

de là namespace package (không có __init__.py, xem CLAUDE.md mục
2), nên pytest không tự đặt gốc repo vào sys.path. Chèn thẳng ở đây thay vì
bắt người chạy phải nhớ set PYTHONPATH.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


import shutil
import socket
import subprocess
import time

import pytest
import redis


def _temp_server(tmp_path):
    binary = shutil.which("redis-server")
    if binary is None:
        pytest.skip("redis-server is not installed")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    state: dict = {}

    def start(appendonly: bool) -> None:
        args = [binary, "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--appendonly", "yes" if appendonly else "no", "--dir", str(tmp_path), "--notify-keyspace-events", "Kh"]
        state["process"] = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                client.ping()
                return
            except redis.ConnectionError:
                time.sleep(0.05)
        pytest.fail("temporary redis-server did not start")

    def stop() -> None:
        process = state.pop("process", None)
        if process is not None:
            process.terminate()
            process.wait(timeout=10)

    client = redis.Redis(host="127.0.0.1", port=port, decode_responses=True)
    client.port = port  # type: ignore[attr-defined]

    def restart(appendonly: bool = True) -> None:
        stop()
        start(appendonly)

    client.restart = restart  # type: ignore[attr-defined]
    start(False)
    try:
        yield client
    finally:
        client.close()
        stop()


@pytest.fixture
def temp_redis(tmp_path):
    """Một redis-server TẠM: cổng tự chọn, chỉ 127.0.0.1, không lưu đĩa (``--appendonly no``). Test tắt đúng tiến trình đã mở. ``temp_redis.restart(appendonly=True)`` cho test khởi động lại."""
    yield from _temp_server(tmp_path)


@pytest.fixture
def mirror_redis(tmp_path):
    """redis-server TẠM THỨ HAI, giả mirror AEN: user ``default`` bị cấm ``CONFIG GET`` (NOPERM) nhưng đọc, ghi và nghe keyspace bình thường."""
    directory = tmp_path / "mirror"
    directory.mkdir()
    for server in _temp_server(directory):
        server.execute_command("ACL", "SETUSER", "default", "-config|get")
        yield server
