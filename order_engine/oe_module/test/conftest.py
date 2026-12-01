"""Cấu hình pytest chung của nhánh test oe_module (ba phần: core_engine, ctrader, metatrader).

Mỗi lần chạy pytest chỉ có MỘT nhánh nền tảng (hai nhánh cùng có `engine.platform_interaction` nên không dùng chung một process):
    python -m pytest ctrader                          (chạy từ thư mục test/; nhánh suy ra từ tên thư mục)
    python -m pytest metatrader
    python -m pytest core_engine --branch=ctrader     test của lõi, chạy trên một nhánh
    python -m pytest core_engine --branch=metatrader
Sổ lệnh trong test luôn là Redis GIẢ (fake_redis); không test nào nối Redis thật. `python run_tests.py` chạy cả sáu lượt và in một bảng.
Đường dẫn: oe_paths.configure(branch) đặt src/core_engine + src/<nhánh> lên sys.path (gộp thành MỘT gói `engine`).
"""

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import oe_paths  # noqa: E402


def pytest_addoption(parser):
    parser.addoption("--branch", action="store", default="", choices=("", "ctrader", "metatrader"),
                     help="nhánh nền tảng đặt cạnh core_engine; bỏ trống = suy ra từ thư mục đang chạy (ctrader/, metatrader/)")


def _branch_of(config):
    branch = config.getoption("--branch")
    if branch:
        return branch
    for arg in config.args:
        parts = os.path.normpath(str(arg).split("::")[0]).split(os.sep)
        for name in oe_paths.BRANCHES:
            if name in parts:
                return name
    raise pytest.UsageError("chưa biết nhánh nền tảng: chạy thư mục ctrader/ hoặc metatrader/, hoặc thêm --branch=ctrader|metatrader")


def pytest_configure(config):
    oe_paths.configure(_branch_of(config))


@pytest.fixture(autouse=True)
def _no_real_redis(request, monkeypatch):
    """Không test nào của lõi và hai nhánh nối Redis thật: `redis.Redis(...)` trả client giả (fake_redis.fake_redis_factory). Test muốn bắt tham số kết nối thì tự thay lại `redis.Redis`."""
    if request.node.nodeid.startswith(("dashboard", "supervisor")):
        return
    import fake_redis
    from engine import redis_connector
    monkeypatch.setattr(redis_connector.redis, "Redis", fake_redis.fake_redis_factory)


@pytest.fixture(autouse=True)
def _isolated_runtime_state():
    """Trạng thái toàn cục của test không rò sang test sau: Redis giả theo đường dẫn, và các sự cố Discord đang mở (engine/record/alerts.py).
    Nếu lõi chưa ghép được với nhánh này (alerts không nạp được) thì chỉ bỏ phần alerts: test nào cần nó sẽ tự báo lỗi nạp."""
    import fake_redis
    try:
        from engine.record import alerts
    except ImportError:
        alerts = None
    fake_redis.reset_servers()
    if alerts is not None:
        alerts.configure(repeat_minutes=30, recovery_stable_seconds=120)
    yield
    fake_redis.reset_servers()
    if alerts is not None:
        alerts.configure(repeat_minutes=30, recovery_stable_seconds=120)
