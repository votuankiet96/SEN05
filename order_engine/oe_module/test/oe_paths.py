"""Đường dẫn của nhánh test oe_module.

Hệ thống được test nằm ở hai thư mục: src/core_engine (phần chung) + src/<nhánh> (ctrader hoặc metatrader). `configure(branch)` (do test/conftest.py gọi một lần, trước khi test nào được nạp)
đặt cả hai lên sys.path — không thư mục nào có __init__.py nên hai thư mục `engine/` gộp thành MỘT gói `engine` — và ghi cùng danh sách đó vào PYTHONPATH để các process con do test bật lên thấy
đúng bố cục này.

Hai bộ test gốc giả định chỉ có MỘT thư mục `src/`; các bản copy dùng những tên dưới đây thay cho nó:
  BRANCH_DIR   thư mục của nhánh (platform_interaction, proto, file cấu hình của nhánh) — chỗ của `_SRC_DIR` cũ
  CORE_DIR     src/core_engine (configuration.py, main.py, engine/*.py, engine/record/*.py)
  PYTHON_PATH  [CORE_DIR, BRANCH_DIR, <nhánh>/engine/proto/generated]
  walk_src()   os.walk qua CẢ HAI thư mục
  module_path("engine.order_booking")  file .py của module, ở thư mục nào có nó
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # oe_module/
SRC = os.path.join(ROOT, "src")
CORE_DIR = os.path.join(SRC, "core_engine")
BRANCHES = ("ctrader", "metatrader")

BRANCH = None
BRANCH_DIR = None
PYTHON_PATH = []


def configure(branch: str) -> None:
    global BRANCH, BRANCH_DIR, PYTHON_PATH
    if branch not in BRANCHES:
        raise ValueError(f"nhánh phải là một trong {BRANCHES}, đang là {branch!r}")
    BRANCH = branch
    BRANCH_DIR = os.path.join(SRC, branch)
    PYTHON_PATH = [CORE_DIR, BRANCH_DIR, os.path.join(BRANCH_DIR, "engine", "proto", "generated")]
    for path in reversed(PYTHON_PATH):
        if path not in sys.path:
            sys.path.insert(0, path)
    inherited = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = os.pathsep.join(PYTHON_PATH + ([inherited] if inherited else []))


def walk_src():
    for base in (CORE_DIR, BRANCH_DIR):
        yield from os.walk(base)


def module_path(dotted: str) -> str:
    relative = os.path.join(*dotted.split(".")) + ".py"
    for base in (BRANCH_DIR, CORE_DIR):
        candidate = os.path.join(base, relative)
        if os.path.exists(candidate):
            return candidate
    return os.path.join(BRANCH_DIR, relative)
